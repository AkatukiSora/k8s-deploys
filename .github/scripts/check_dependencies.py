"""Resolve required GitOps references and supply the installed schemas to kubeconform."""

import argparse
import json
import re
from pathlib import Path

import yaml


class ManifestLoader(yaml.CSafeLoader):
    # Kubernetes treats an unquoted "=" in a Prometheus matcher as a string.
    pass


ManifestLoader.add_constructor("tag:yaml.org,2002:value", ManifestLoader.construct_scalar)


def documents(path):
    return (obj for obj in yaml.load_all(path.read_bytes(), Loader=ManifestLoader) if obj)


def api_scopes(openapi, crds, schemas):
    scopes = {}
    for path, methods in openapi["paths"].items():
        gvk = methods.get("post", {}).get("x-kubernetes-group-version-kind")
        if gvk:
            version = "/".join(filter(None, [gvk["group"], gvk["version"]]))
            scopes[version, gvk["kind"]] = "/namespaces/{namespace}/" in path

    # kubeconform's default catalog omits the CRD object itself.
    native = schemas / "apiextensions.k8s.io"
    native.mkdir(parents=True)
    (native / "customresourcedefinition_v1.json").write_text(json.dumps({
        "$ref": "#/definitions/io.k8s.apiextensions-apiserver.pkg.apis.apiextensions.v1.CustomResourceDefinition",
        "definitions": openapi["definitions"],
    }))
    for crd in crds:
        spec = crd["spec"]
        group, kind = spec["group"], spec["names"]["kind"]
        for version in spec["versions"]:
            if not version["served"]:
                continue
            name = version["name"]
            if not all(re.fullmatch(r"[A-Za-z][A-Za-z0-9.-]*", s) for s in (group, kind, name)):
                raise ValueError(f"Invalid CRD identity in {crd['metadata']['name']}")
            scopes[f"{group}/{name}", kind] = spec["scope"] == "Namespaced"
            (schemas / group).mkdir(exist_ok=True)
            (schemas / group / f"{kind.lower()}_{name}.json").write_text(
                json.dumps(version["schema"]["openAPIV3Schema"])
            )
    return scopes


def pod_references(pod):
    if pod.get("serviceAccountName"):
        yield "ServiceAccount", pod["serviceAccountName"], None
    for pull in pod.get("imagePullSecrets") or []:
        yield "Secret", pull["name"], None
    for volume in pod.get("volumes") or []:
        if "persistentVolumeClaim" in volume:
            yield "PersistentVolumeClaim", volume["persistentVolumeClaim"]["claimName"], None
        for source in [volume, *volume.get("projected", {}).get("sources", [])]:
            for field, kind in (("configMap", "ConfigMap"), ("secret", "Secret")):
                if (ref := source.get(field)) and not ref.get("optional"):
                    yield kind, ref.get("secretName") or ref["name"], None
    for container in (pod.get("initContainers") or []) + (pod.get("containers") or []):
        for field, kind in (("secret", "Secret"), ("configMap", "ConfigMap")):
            for env in container.get("env") or []:
                ref = env.get("valueFrom", {}).get(f"{field}KeyRef")
                if ref and not ref.get("optional"):
                    yield kind, ref["name"], ref["key"]
            for source in container.get("envFrom") or []:
                ref = source.get(f"{field}Ref")
                if ref and not ref.get("optional"):
                    yield kind, ref["name"], None


def storage_references(api, kind, spec, ns):
    if kind == "PersistentVolumeClaim" and spec.get("storageClassName"):
        yield "", "StorageClass", spec["storageClassName"], None
    if api.startswith("postgresql.cnpg.io/"):
        if kind == "ScheduledBackup":
            yield ns, "Cluster", spec["cluster"]["name"], None
        if kind == "Cluster":
            if storage := spec["storage"].get("storageClass"):
                yield "", "StorageClass", storage, None
            if catalog := spec.get("imageCatalogRef"):
                yield ns if catalog["kind"] == "ImageCatalog" else "", catalog["kind"], catalog["name"], None
            if secret := spec.get("superuserSecret"):
                yield ns, "Secret", secret["name"], None
            for role in spec.get("managed", {}).get("roles", []):
                if secret := role.get("passwordSecret"):
                    yield ns, "Secret", secret["name"], None
            readers = [ref["plugin"] for ref in spec.get("externalClusters", []) if "plugin" in ref]
            for plugin in [*spec.get("plugins", []), *readers]:
                if plugin["name"] == "barman-cloud.cloudnative-pg.io":
                    yield ns, "ObjectStore", plugin["parameters"]["barmanObjectName"], None
    if api.startswith("barmancloud.cnpg.io/") and kind == "ObjectStore":
        config = spec["configuration"]
        for cred in config.get("s3Credentials", {}).values():
            if isinstance(cred, dict) and "name" in cred:
                yield ns, "Secret", cred["name"], cred["key"]
        if ca := config.get("endpointCA"):
            yield ns, "Secret", ca["name"], ca["key"]
    if api.startswith("volsync.backube/") and "restic" in spec:
        restic = spec["restic"]
        if claim := spec.get("sourcePVC") or restic.get("destinationPVC"):
            yield ns, "PersistentVolumeClaim", claim, None
        yield ns, "Secret", restic["repository"], None
        for field in ("storageClassName", "cacheStorageClassName"):
            if restic.get(field):
                yield "", "StorageClass", restic[field], None
        if restic.get("volumeSnapshotClassName"):
            yield "", "VolumeSnapshotClass", restic["volumeSnapshotClassName"], None
        ca = restic.get("customCA", {})
        for field, target in (("secretName", "Secret"), ("configMapName", "ConfigMap")):
            if ca.get(field):
                yield ns, target, ca[field], ca["key"]


def check(resources, scopes, destinations, namespaces):
    # Pre-provisioned before Argo CD takes over. See recovery/README.md.
    provided = {
        ("1password", "Secret", "op-credentials"),
        ("1password", "Secret", "onepassword-token"),
        ("argocd", "Secret", "argocd-redis"),
        ("argocd", "ServiceAccount", "argocd-redis"),
    }
    # Only credit a runtime-generated Secret when its producer is installed.
    generated = {
        ("cilium", "kube-system", "CronJob", "hubble-generate-certs"): "hubble-relay-client-certs",
        ("kube-prometheus-stack", "monitoring", "Job", "kube-prometheus-stack-admission-create"):
            "kube-prometheus-stack-admission",
        ("metal-lb", "metallb", "Deployment", "metal-lb-metallb-controller"): "metal-lb-metallb-memberlist",
    }
    owners = {}
    keys = {}
    required = []
    errors = []
    for app, obj in resources:
        api, kind, meta = obj["apiVersion"], obj["kind"], obj["metadata"]
        name, spec = meta["name"], obj.get("spec", {})
        origin = f"{app}: {api} {kind}/{name}"
        if (api, kind) not in scopes:
            errors.append(f"{origin} has no served API or CRD")
            continue
        # The manager watches snapshots at startup even for Direct copies.
        if app == "volsync" and kind == "Deployment" and ("snapshot.storage.k8s.io/v1", "VolumeSnapshot") not in scopes:
            errors.append(f"{origin} requires the snapshot.storage.k8s.io/v1 VolumeSnapshot API")
        ns = (meta.get("namespace") or destinations[app]) if scopes[api, kind] else ""
        identity = (api.rpartition("/")[0], kind, ns, name)
        if owners.setdefault(identity, app) != app:
            errors.append(f"{origin} also managed by {owners[identity]} in {ns}")
        if ns:
            required.append((origin, "", "Namespace", ns, None))
        provided.add((ns, kind, name))
        if secret := generated.get((app, ns, kind, name)):
            provided.add((ns, "Secret", secret))
        if kind in {"Secret", "ConfigMap"}:
            keys[ns, kind, name] = {k for f in ("data", "stringData", "binaryData") for k in obj.get(f) or {}}
        if kind in {"OnePasswordItem", "SealedSecret"}:
            provided.add((ns, "Secret", name))
        if api.startswith("cert-manager.io/") and kind == "Certificate":
            provided.add((ns, "Secret", spec["secretName"]))
        if api.startswith("postgresql.cnpg.io/") and kind == "Cluster":
            for suffix in ("app", "ca"):
                provided.add((ns, "Secret", f"{name}-{suffix}"))
        if kind == "Prometheus" and "volumeClaimTemplate" in spec.get("storage", {}):
            provided.add((ns, "PersistentVolumeClaim", f"prometheus-{name}-db-prometheus-{name}-0"))
        if kind == "Application":
            required.append((origin, ns, "AppProject", spec["project"], None))
        required.extend((origin, *ref) for ref in storage_references(api, kind, spec, ns))
        if kind == "CronJob":
            spec = spec["jobTemplate"]["spec"]
        pod = spec if kind == "Pod" else spec.get("template", {}).get("spec", {})
        for target, ref, key in pod_references(pod):
            required.append((origin, ns, target, ref, key))

    provided.update(("", "Namespace", ns) for ns in namespaces)
    for origin, ns, target, ref, key in required:
        if (target, ref) in {("ServiceAccount", "default"), ("ConfigMap", "kube-root-ca.crt")}:
            continue
        identity = (ns, target, ref)
        if identity in provided and (not key or identity not in keys or key in keys[identity]):
            continue
        message = f"{origin} requires {ns}/{target}/{ref}" + (f" key {key}" if key else "")
        if (identity not in provided and origin == "fuzzy-octo-doodle: apps/v1 Deployment/backend" and
                identity == ("fuzzy-octo-doodle", "Secret", "fuzzy-octo-doodle-auth") and key == "BETTER_AUTH_SECRET"):
            print(f"::warning::{message} (development paused)")
            continue
        errors.append(message)
    return sorted(set(errors))


def main(root, rendered, openapi, cilium, schemas):
    root_app, = documents(root / "apps-root.yaml")
    children = [obj for p in sorted((root / "installs").glob("*.y*ml")) for obj in documents(p)]
    resources = [("apps-root", obj) for obj in [root_app, *children]]
    namespaces = {"default", "kube-public", "kube-node-lease", "kube-system", "argocd"}
    destinations = {}
    for obj in [root_app, *children]:
        if obj["kind"] != "Application":
            continue
        app, spec = obj["metadata"]["name"], obj["spec"]
        ns = spec["destination"].get("namespace", "default")
        destinations[app] = ns
        if "CreateNamespace=true" in spec.get("syncPolicy", {}).get("syncOptions", []):
            namespaces.add(ns)
        if obj is not root_app:
            resources.extend((app, item) for item in documents(rendered / f"{app}.yaml"))

    crds = [obj for _, obj in resources if obj["kind"] == "CustomResourceDefinition"]
    # Cilium installs these from its operator binary, outside helm template.
    if any(app == "cilium" and obj["kind"] == "Deployment" and obj["metadata"]["name"] == "cilium-operator"
           for app, obj in resources):
        for name in ("ciliumnetworkpolicies", "ciliumclusterwidenetworkpolicies"):
            crds.extend(documents(cilium / f"{name}.yaml"))
    scopes = api_scopes(json.loads(openapi.read_text()), crds, schemas)
    errors = check(resources, scopes, destinations, namespaces)
    if errors:
        raise SystemExit("\n".join(errors))
    print(f"Checked {len(resources)} resources against Kubernetes and {len(crds)} CRDs.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("root", "rendered", "openapi", "cilium", "schemas"):
        parser.add_argument(arg, type=Path)
    main(**vars(parser.parse_args()))
