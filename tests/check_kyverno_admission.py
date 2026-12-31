"""Exercise admission without persisting any workloads. Pass a kubeconfig context."""

import argparse
import json
import subprocess
from copy import deepcopy


def probe(context, obj, rejection=None):
    response = subprocess.run(
        ["kubectl", "--context", context, "create", "--dry-run=server", "-f", "-", "-o", "json"],
        input=json.dumps(obj), text=True, capture_output=True,
    )
    name = f"{obj['kind']} {obj['metadata']['namespace']}/{obj['metadata']['name']}"
    if rejection:
        if not response.returncode or rejection not in response.stderr:
            raise SystemExit(f"{name} expected rejection by {rejection}. {response.stderr}")
        print(f"Denied {name} ({rejection})")
        return
    if response.returncode:
        raise SystemExit(f"{name} unexpectedly denied. {response.stderr}")
    print(f"Accepted {name}")
    return json.loads(response.stdout)["spec"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("context")
    context = parser.parse_args().context
    pod = {
        "apiVersion": "v1", "kind": "Pod",
        "metadata": {"namespace": "coder-worker", "name": "sandbox-admission-probe"},
        "spec": {
            "automountServiceAccountToken": True,
            "securityContext": {"runAsUser": 1000},
            "containers": [{
                "name": "probe", "image": "registry.k8s.io/pause:3.10",
                "resources": {"limits": {"cpu": "1", "memory": "1Gi", "ephemeral-storage": "1Gi"}},
            }],
        },
    }
    template = {"metadata": {"labels": {"app": "probe"}}, "spec": pod["spec"]}
    deployment = {
        "apiVersion": "apps/v1", "kind": "Deployment", "metadata": pod["metadata"],
        "spec": {"selector": {"matchLabels": template["metadata"]["labels"]}, "template": template},
    }
    cron = {
        "apiVersion": "batch/v1", "kind": "CronJob", "metadata": pod["metadata"],
        "spec": {"schedule": "0 0 * * *", "jobTemplate": {"spec": {"template": deepcopy(template)}}},
    }
    cron["spec"]["jobTemplate"]["spec"]["template"]["spec"]["restartPolicy"] = "Never"
    for spec in (
        probe(context, pod),
        probe(context, deployment)["template"]["spec"],
        probe(context, cron)["jobTemplate"]["spec"]["template"]["spec"],
    ):
        if not (
            spec.get("runtimeClassName") == "gvisor"
            and spec.get("automountServiceAccountToken") is False
            and spec["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
            and spec["securityContext"]["runAsUser"] == 1000
        ):
            raise SystemExit("Incorrect sandbox defaults or existing fields lost")

    explicit = deepcopy(pod)
    explicit["spec"]["securityContext"]["seccompProfile"] = {"type": "Localhost", "localhostProfile": "test.json"}
    if probe(context, explicit)["securityContext"] != explicit["spec"]["securityContext"]:
        raise SystemExit("Explicit seccomp profile changed")
    explicit["spec"]["securityContext"]["seccompProfile"] = {"type": "Unconfined"}
    probe(context, explicit, "coder-worker-sandbox")
    del pod["spec"]["containers"][0]["resources"]["limits"]["ephemeral-storage"]
    probe(context, pod, "coder-worker-sandbox")
    probe(context, deployment, "coder-worker-sandbox")
    outside = deepcopy(pod)
    outside["metadata"]["namespace"] = "default"
    if "runtimeClassName" in probe(context, outside):
        raise SystemExit("Sandbox mutation escaped coder-worker")

    for kind, namespace, name in [
        ("DaemonSet", "kube-system", "kube-router"),
        ("DaemonSet", "kube-system", "unrelated-probe"),
        ("DaemonSet", "default", "kube-router"),
        ("Deployment", "kube-system", "kube-router"),
    ]:
        controller = dict(deployment, kind=kind, metadata={"name": name, "namespace": namespace})
        exact = (kind, namespace, name) == ("DaemonSet", "kube-system", "kube-router")
        probe(context, controller, "deny-kube-router-service-proxy" if exact else None)


if __name__ == "__main__":
    main()
