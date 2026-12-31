"""Render a recovery plan offline. Never contacts a cluster or starts a restore."""

import argparse
import re
from datetime import UTC, datetime
from pathlib import Path

import yaml


def resource(version, kind, namespace, name, spec):
    return {
        "apiVersion": version, "kind": kind,
        "metadata": {"namespace": namespace, "name": name},
        "spec": spec,
    }


def prepare(rendered, points):
    run = points["run"]
    if not isinstance(run, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,19}", run):
        raise ValueError("Choose a new run ID (1-20 lower-case letters, digits or hyphens)")
    resources = {}
    namespaces = {
        app["metadata"]["name"]: app["spec"]["destination"].get("namespace", "default")
        for path in (Path(__file__).resolve().parents[1] / "installs").glob("*.y*ml")
        for app in yaml.safe_load_all(path.read_text())
        if app and app["kind"] == "Application"
    }
    # Only decode inputs used by recovery. In particular, never export
    # generated Helm Secrets, workload env, hooks or backup schedules.
    kinds = {"PersistentVolumeClaim", "Prometheus", "OnePasswordItem", "ImageCatalog",
             "ObjectStore", "Cluster", "ScheduledBackup", "ReplicationSource"}
    for path in sorted(rendered.glob("*.yaml")):
        for text in re.split(r"^---[ \t]*(?:#.*)?$", path.read_text(), flags=re.MULTILINE):
            kind = re.search(r"^kind: (\S+)", text, re.MULTILINE)
            if not kind or kind[1] not in kinds:
                continue
            obj = yaml.safe_load(text)
            meta = obj["metadata"]
            ns = meta.get("namespace") or namespaces[path.stem]
            name = meta["name"]
            key = (obj["kind"], ns, name)
            if key in resources:
                raise ValueError(f"Ambiguous source {key}")
            resources[key] = resource(obj["apiVersion"], obj["kind"], ns, name, obj["spec"])

    sources = {(ns, name): obj["spec"] for (kind, ns, name), obj in resources.items()
               if kind == "ReplicationSource"}
    clusters = {(ns, obj["spec"]["cluster"]["name"]) for (kind, ns, _), obj in resources.items()
                if kind == "ScheduledBackup"}
    excluded = {f"{ns}/{name}" for (kind, ns, name), obj in resources.items()
                if kind == "Cluster" and obj["apiVersion"].startswith("postgresql.cnpg.io/")
                and (ns, name) not in clusters}
    if excluded != set(points["excludedPostgres"]):
        raise ValueError(f"Review CNPG clusters without scheduled backups {sorted(excluded)}")
    for group, inventory in [("volumes", sources), ("postgres", clusters)]:
        names = {name for _, name in inventory}
        if not names or len(names) != len(inventory) or names != set(points[group]):
            raise ValueError(f"Check {group} against the rendered inventory {sorted(names)}")
        for name, timestamp in points[group].items():
            if group == "volumes" and name == "vikunja-data" and timestamp == "empty-if-unreferenced":
                continue
            if not isinstance(timestamp, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", timestamp):
                raise ValueError(f"Supply a quoted UTC recovery time for {name}")
            if datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC) > datetime.now(UTC):
                raise ValueError(f"The recovery time for {name} is in the future")

    plan = {}
    for (ns, name), source in sources.items():
        claim = source["sourcePVC"]
        if name == "prometheus-db":
            prometheus = resources["Prometheus", ns, "kube-prometheus-stack-prometheus"]
            template = prometheus["spec"]["storage"]["volumeClaimTemplate"]["spec"]
            pvc = resource("v1", "PersistentVolumeClaim", ns, claim, template)
        else:
            pvc = resources["PersistentVolumeClaim", ns, claim]
        if pvc["spec"].keys() & {"volumeName", "dataSource", "dataSourceRef", "selector"}:
            raise ValueError(f"{claim} must provision an empty volume")
        restic = {key: value for key, value in source["restic"].items()
                  if key in {"repository", "cacheCapacity", "cacheStorageClassName", "moverSecurityContext"}}
        if name == "prometheus-db":
            restic["moverSecurityContext"] = {"runAsUser": 0, "runAsGroup": 0, "fsGroup": 0}
        repo = restic["repository"]
        plan[f"items/{ns}-{repo}"] = resources["OnePasswordItem", ns, repo]
        plan[f"claims/{name}"] = pvc
        if points["volumes"][name] == "empty-if-unreferenced":
            continue
        plan[f"destinations/{name}"] = resource(
            "volsync.backube/v1alpha1", "ReplicationDestination", ns, f"restore-{name}",
            {"paused": True, "trigger": {"manual": run},
             "restic": dict(restic, destinationPVC=claim, copyMethod="Direct",
                            restoreAsOf=points["volumes"][name])},
        )

    for ns, name in sorted(clusters):
        cluster = resources["Cluster", ns, name]
        spec = cluster["spec"]
        # Keep the old archive exclusively on the recovery side. The write
        # plugin is restored from Git only after choosing a fresh destination.
        plugin, = spec.pop("plugins")
        if plugin["name"] != "barman-cloud.cloudnative-pg.io" or not plugin["isWALArchiver"]:
            raise ValueError(f"Unsupported archive for {name}")
        params = plugin["parameters"]
        store = resources["ObjectStore", ns, params["barmanObjectName"]]
        config = store["spec"]["configuration"]
        reader = f"{name}-recovery-source"
        plan[f"archives/{name}"] = resource(
            store["apiVersion"], "ObjectStore", ns, reader, {"configuration": config}
        )
        secrets = {ref["name"] for ref in config["s3Credentials"].values()}
        for role in spec.get("managed", {}).get("roles", []):
            if "passwordSecret" in role:
                secrets.add(role["passwordSecret"]["name"])
        if "superuserSecret" in spec:
            secrets.add(spec["superuserSecret"]["name"])
        if "imageCatalogRef" in spec:
            catalog = spec["imageCatalogRef"]
            plan[f"catalogs/{name}"] = resources[catalog["kind"], ns, catalog["name"]]
        if ("OnePasswordItem", ns, f"{name}-app") in resources:
            secrets.add(f"{name}-app")
        for secret in secrets:
            plan[f"items/{ns}-{secret}"] = resources["OnePasswordItem", ns, secret]
        bootstrap = spec["bootstrap"]
        initial = bootstrap.get("initdb", bootstrap.get("recovery", {}))
        spec["bootstrap"] = {"recovery": {
            "source": "backup", "database": initial.get("database", "app"),
            "owner": initial.get("owner", "app"),
            "recoveryTarget": {"targetTime": points["postgres"][name]},
        }}
        spec["externalClusters"] = [{"name": "backup", "plugin": {
            "name": plugin["name"],
            "parameters": {"barmanObjectName": reader, "serverName": params.get("serverName", name)},
        }}]
        plan[f"postgres/{name}"] = cluster
    return plan


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rendered", type=Path)
    parser.add_argument("points", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    manifests = prepare(args.rendered, yaml.safe_load(args.points.read_text()))
    if "claims/vikunja-data" in manifests and "destinations/vikunja-data" not in manifests:
        print("No Vikunja file restore planned. Verify the recovered database has no file references before startup.")
    args.output.mkdir(mode=0o700)
    for key, manifest in sorted(manifests.items()):
        path = args.output / f"{key}.yaml"
        path.parent.mkdir(exist_ok=True)
        path.write_text(yaml.safe_dump(manifest, sort_keys=False))
    print(f"Wrote {len(manifests)} offline manifests under {args.output}")
