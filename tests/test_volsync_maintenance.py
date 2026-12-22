import json
import subprocess
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
MAINTENANCE_ROOT = REPOSITORY_ROOT / "apps" / "volsync" / "maintenance"
EXPECTED_JOBS = {
    "hermes": ("volsync-unlock-hermes-data", "2,32 * * * *", "volsync-restic-hermes-data"),
    "immich": ("volsync-unlock-immich-library", "4,34 * * * *", "volsync-restic-immich-library"),
    "influxdb": ("volsync-unlock-influxdb2-data", "6,36 * * * *", "volsync-restic-influxdb2"),
    "monitoring": ("volsync-unlock-prometheus-db", "8,38 * * * *", "volsync-restic-prometheus-db"),
    "nextcloud": ("volsync-unlock-nextcloud-data", "10,40 * * * *", "volsync-restic-nextcloud-data"),
    "vikunja": ("volsync-unlock-vikunja-data", "12,42 * * * *", "volsync-restic-vikunja-data"),
}


def render_resources():
    rendered = subprocess.run(
        ["kubectl", "kustomize", str(MAINTENANCE_ROOT)],
        check=True,
        capture_output=True,
        text=True,
        cwd=REPOSITORY_ROOT,
    )
    objects = subprocess.run(
        ["kubectl", "create", "--dry-run=client", "--validate=false", "-f", "-", "-o", "json"],
        input=rendered.stdout,
        check=True,
        capture_output=True,
        text=True,
        cwd=REPOSITORY_ROOT,
    ).stdout
    decoder = json.JSONDecoder()
    resources = []
    while objects.strip():
        objects = objects.lstrip()
        resource, end = decoder.raw_decode(objects)
        resources.append(resource)
        objects = objects[end:]
    return resources


class VolSyncMaintenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.resources = render_resources()

    def test_only_six_namespaced_unlock_jobs_and_policies_render(self):
        self.assertEqual(
            {resource["kind"] for resource in self.resources},
            {"CronJob", "CiliumNetworkPolicy"},
        )
        jobs = [resource for resource in self.resources if resource["kind"] == "CronJob"]
        policies = [resource for resource in self.resources if resource["kind"] == "CiliumNetworkPolicy"]
        self.assertEqual(len(jobs), len(EXPECTED_JOBS))
        self.assertEqual(len(policies), len(EXPECTED_JOBS))
        self.assertEqual(
            {
                resource["metadata"]["namespace"]: resource["metadata"]["name"]
                for resource in jobs
            },
            {namespace: values[0] for namespace, values in EXPECTED_JOBS.items()},
        )
        self.assertEqual(
            {resource["metadata"]["namespace"] for resource in policies},
            set(EXPECTED_JOBS),
        )

        for job in jobs:
            namespace = job["metadata"]["namespace"]
            self.assertEqual(job["spec"]["schedule"], EXPECTED_JOBS[namespace][1])
            self.assertEqual(job["spec"]["timeZone"], "Etc/UTC")
            self.assertEqual(job["spec"]["concurrencyPolicy"], "Forbid")
            self.assertEqual(job["spec"]["successfulJobsHistoryLimit"], 1)
            self.assertEqual(job["spec"]["failedJobsHistoryLimit"], 3)
            job_spec = job["spec"]["jobTemplate"]["spec"]
            self.assertNotIn("ttlSecondsAfterFinished", job_spec)
            container = job_spec["template"]["spec"]["containers"][0]
            self.assertEqual(container["envFrom"][0]["secretRef"]["name"], EXPECTED_JOBS[namespace][2])

    def test_unlock_jobs_use_only_restic_stale_unlock_with_restricted_pods(self):
        jobs = [resource for resource in self.resources if resource["kind"] == "CronJob"]
        for job in jobs:
            pod_spec = job["spec"]["jobTemplate"]["spec"]["template"]["spec"]
            container = pod_spec["containers"][0]
            self.assertEqual(container["command"], ["restic"])
            self.assertEqual(container["args"], ["unlock", "--no-cache"])
            self.assertRegex(container["image"], r"^quay\.io/backube/volsync:[^@]+@sha256:[0-9a-f]{64}$")
            self.assertFalse(pod_spec["automountServiceAccountToken"])
            self.assertEqual(pod_spec["securityContext"]["runAsUser"], 10000)
            self.assertEqual(pod_spec["securityContext"]["runAsGroup"], 10000)
            self.assertTrue(pod_spec["securityContext"]["runAsNonRoot"])
            self.assertEqual(pod_spec["securityContext"]["seccompProfile"]["type"], "RuntimeDefault")
            self.assertFalse(container["securityContext"]["allowPrivilegeEscalation"])
            self.assertTrue(container["securityContext"]["readOnlyRootFilesystem"])
            self.assertEqual(container["securityContext"]["capabilities"]["drop"], ["ALL"])
            self.assertEqual(container["env"], [{"name": "HOME", "value": "/tmp"}])
            self.assertEqual(container["volumeMounts"], [{"name": "tmp", "mountPath": "/tmp"}])
            self.assertEqual(
                pod_spec["volumes"],
                [{"name": "tmp", "emptyDir": {"sizeLimit": "64Mi"}}],
            )
            self.assertEqual(
                container["resources"],
                {
                    "requests": {"cpu": "50m", "memory": "64Mi"},
                    "limits": {"cpu": "500m", "memory": "256Mi"},
                },
            )
            self.assertEqual(job["spec"]["startingDeadlineSeconds"], 300)
            self.assertEqual(job["spec"]["jobTemplate"]["spec"]["activeDeadlineSeconds"], 600)
            self.assertEqual(job["spec"]["jobTemplate"]["spec"]["backoffLimit"], 1)
            self.assertEqual(pod_spec["restartPolicy"], "Never")
            self.assertEqual(pod_spec["terminationGracePeriodSeconds"], 30)

    def test_egress_is_limited_to_cluster_dns_and_b2_for_dedicated_unlock_pods(self):
        policies = [resource for resource in self.resources if resource["kind"] == "CiliumNetworkPolicy"]
        for policy in policies:
            selector = policy["spec"]["endpointSelector"]["matchLabels"]
            self.assertEqual(
                selector,
                {
                    "app.kubernetes.io/name": "volsync-maintenance",
                    "app.kubernetes.io/component": "restic-unlock",
                },
            )
            self.assertNotIn("app.kubernetes.io/created-by", selector)
            rules = policy["spec"]["egress"]
            self.assertEqual(len(rules), 2)
            dns_rule = next(rule for rule in rules if "toEndpoints" in rule)
            fqdn_rule = next(rule for rule in rules if "toFQDNs" in rule)
            self.assertEqual(
                dns_rule["toEndpoints"][0]["matchLabels"],
                {
                    "k8s:io.kubernetes.pod.namespace": "kube-system",
                    "k8s:k8s-app": "kube-dns",
                },
            )
            self.assertEqual(
                {port["port"] for port in dns_rule["toPorts"][0]["ports"]},
                {"53"},
            )
            self.assertEqual(
                {port["protocol"] for port in dns_rule["toPorts"][0]["ports"]},
                {"TCP", "UDP"},
            )
            self.assertEqual(
                {entry["matchPattern"] for entry in dns_rule["toPorts"][0]["rules"]["dns"]},
                {"*.backblazeb2.com", "*.*.backblazeb2.com"},
            )
            self.assertEqual(
                {entry["matchPattern"] for entry in fqdn_rule["toFQDNs"]},
                {"*.backblazeb2.com", "*.*.backblazeb2.com"},
            )
            self.assertEqual(fqdn_rule["toPorts"][0]["ports"], [{"port": "443", "protocol": "TCP"}])


if __name__ == "__main__":
    unittest.main()
