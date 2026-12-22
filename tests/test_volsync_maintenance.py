import unittest
from pathlib import Path

import yaml


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
MAINTENANCE_ROOT = REPOSITORY_ROOT / "apps" / "volsync" / "maintenance"
EXPECTED_JOBS = {
    "hermes": ("volsync-unlock-hermes-data", "-hermes-data", "2,32 * * * *", "volsync-restic-hermes-data"),
    "immich": ("volsync-unlock-immich-library", "-immich-library", "4,34 * * * *", "volsync-restic-immich-library"),
    "influxdb": ("volsync-unlock-influxdb2-data", "-influxdb2-data", "6,36 * * * *", "volsync-restic-influxdb2"),
    "monitoring": ("volsync-unlock-prometheus-db", "-prometheus-db", "8,38 * * * *", "volsync-restic-prometheus-db"),
    "nextcloud": ("volsync-unlock-nextcloud-data", "-nextcloud-data", "10,40 * * * *", "volsync-restic-nextcloud-data"),
    "vikunja": ("volsync-unlock-vikunja-data", "-vikunja-data", "12,42 * * * *", "volsync-restic-vikunja-data"),
}
EXPECTED_IMAGE = (
    "quay.io/backube/volsync:0.16.0@"
    "sha256:0d03a6aad57569eba2c0eaa0848cf4a908d9744b372ff2224bb291a320f36d76"
)


def load_yaml(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


class VolSyncMaintenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root_kustomization = load_yaml(MAINTENANCE_ROOT / "kustomization.yaml")
        cls.base_kustomization = load_yaml(MAINTENANCE_ROOT / "base" / "kustomization.yaml")
        cls.cronjob = load_yaml(MAINTENANCE_ROOT / "base" / "cronjob.yaml")
        cls.policy = load_yaml(MAINTENANCE_ROOT / "base" / "network-policy.yaml")

    def test_root_composes_only_six_overlays_over_two_base_resources(self):
        self.assertEqual(
            self.root_kustomization["resources"],
            [f"overlays/{namespace}" for namespace in EXPECTED_JOBS],
        )
        self.assertEqual(self.base_kustomization["resources"], ["cronjob.yaml", "network-policy.yaml"])
        self.assertEqual(self.cronjob["kind"], "CronJob")
        self.assertEqual(self.policy["kind"], "CiliumNetworkPolicy")

    def test_namespace_overlays_preserve_exact_job_secret_and_schedule_mapping(self):
        self.assertEqual(set(EXPECTED_JOBS), {"hermes", "immich", "influxdb", "monitoring", "nextcloud", "vikunja"})
        secrets = set()
        for namespace, (job_name, suffix, schedule, secret_name) in EXPECTED_JOBS.items():
            overlay_root = MAINTENANCE_ROOT / "overlays" / namespace
            overlay = load_yaml(overlay_root / "kustomization.yaml")
            patch = load_yaml(overlay_root / "cronjob.yaml")
            self.assertEqual(overlay["namespace"], namespace)
            self.assertEqual(overlay["nameSuffix"], suffix)
            self.assertEqual(overlay["resources"], ["../../base"])
            self.assertEqual(overlay["patches"], [{"path": "cronjob.yaml"}])
            self.assertEqual(patch["metadata"]["name"], self.cronjob["metadata"]["name"])
            self.assertEqual(patch["spec"]["schedule"], schedule)
            patched_container = patch["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"][0]
            self.assertEqual(patched_container["envFrom"], [{"secretRef": {"name": secret_name}}])
            self.assertEqual(self.cronjob["metadata"]["name"] + suffix, job_name)
            secrets.add(secret_name)
        self.assertEqual(len(secrets), len(EXPECTED_JOBS))

    def test_base_job_runs_only_pinned_restic_unlock_with_restricted_pod_settings(self):
        job = self.cronjob
        expected_labels = {
            "app.kubernetes.io/name": "volsync-maintenance",
            "app.kubernetes.io/component": "restic-unlock",
        }
        self.assertEqual(job["metadata"]["labels"], expected_labels)
        self.assertEqual(job["spec"]["jobTemplate"]["spec"]["template"]["metadata"]["labels"], expected_labels)
        self.assertEqual(job["spec"]["schedule"], "2,32 * * * *")
        self.assertEqual(job["spec"]["timeZone"], "Etc/UTC")
        self.assertEqual(job["spec"]["concurrencyPolicy"], "Forbid")
        self.assertEqual(job["spec"]["startingDeadlineSeconds"], 300)
        self.assertEqual(job["spec"]["successfulJobsHistoryLimit"], 1)
        self.assertEqual(job["spec"]["failedJobsHistoryLimit"], 3)
        job_spec = job["spec"]["jobTemplate"]["spec"]
        self.assertEqual(job_spec["activeDeadlineSeconds"], 600)
        self.assertEqual(job_spec["backoffLimit"], 1)
        self.assertNotIn("ttlSecondsAfterFinished", job_spec)
        pod_spec = job_spec["template"]["spec"]
        container = pod_spec["containers"][0]
        self.assertEqual(container["image"], EXPECTED_IMAGE)
        self.assertEqual(container["command"], ["restic"])
        self.assertEqual(container["args"], ["unlock", "--no-cache"])
        self.assertFalse(pod_spec["automountServiceAccountToken"])
        self.assertEqual(pod_spec["restartPolicy"], "Never")
        self.assertEqual(pod_spec["terminationGracePeriodSeconds"], 30)
        self.assertEqual(
            pod_spec["securityContext"],
            {
                "runAsNonRoot": True,
                "runAsUser": 10000,
                "runAsGroup": 10000,
                "seccompProfile": {"type": "RuntimeDefault"},
            },
        )
        self.assertEqual(
            container["securityContext"],
            {
                "allowPrivilegeEscalation": False,
                "readOnlyRootFilesystem": True,
                "capabilities": {"drop": ["ALL"]},
            },
        )
        self.assertEqual(container["env"], [{"name": "HOME", "value": "/tmp"}])
        self.assertEqual(container["volumeMounts"], [{"name": "tmp", "mountPath": "/tmp"}])
        self.assertEqual(pod_spec["volumes"], [{"name": "tmp", "emptyDir": {"sizeLimit": "64Mi"}}])
        self.assertEqual(
            container["resources"],
            {
                "requests": {"cpu": "50m", "memory": "64Mi"},
                "limits": {"cpu": "500m", "memory": "256Mi"},
            },
        )

    def test_egress_policy_selects_only_dedicated_pods_and_limits_dns_and_b2(self):
        policy = self.policy["spec"]
        self.assertEqual(
            policy["endpointSelector"]["matchLabels"],
            {
                "app.kubernetes.io/name": "volsync-maintenance",
                "app.kubernetes.io/component": "restic-unlock",
            },
        )
        rules = policy["egress"]
        self.assertEqual(len(rules), 2)
        dns_rule = next(rule for rule in rules if "toEndpoints" in rule)
        fqdn_rule = next(rule for rule in rules if "toFQDNs" in rule)
        self.assertEqual(
            dns_rule["toEndpoints"][0]["matchLabels"],
            {"k8s:io.kubernetes.pod.namespace": "kube-system", "k8s:k8s-app": "kube-dns"},
        )
        dns_ports = dns_rule["toPorts"][0]["ports"]
        self.assertEqual({(port["port"], port["protocol"]) for port in dns_ports}, {("53", "TCP"), ("53", "UDP")})
        patterns = {"*.backblazeb2.com", "*.*.backblazeb2.com"}
        self.assertEqual({entry["matchPattern"] for entry in dns_rule["toPorts"][0]["rules"]["dns"]}, patterns)
        self.assertEqual({entry["matchPattern"] for entry in fqdn_rule["toFQDNs"]}, patterns)
        self.assertEqual(fqdn_rule["toPorts"][0]["ports"], [{"port": "443", "protocol": "TCP"}])

    def test_application_uses_existing_namespace_without_prune_or_create_namespace(self):
        application = load_yaml(REPOSITORY_ROOT / "installs" / "volsync-maintenance.yaml")
        self.assertEqual(application["metadata"]["name"], "volsync-maintenance")
        self.assertEqual(application["spec"]["project"], "platform")
        self.assertEqual(application["spec"]["source"]["path"], "apps/volsync/maintenance")
        self.assertEqual(application["spec"]["destination"]["namespace"], "volsync-system")
        self.assertEqual(application["spec"]["syncPolicy"]["automated"], {"selfHeal": True})
        self.assertNotIn("CreateNamespace=true", application["spec"].get("syncPolicy", {}).get("syncOptions", []))


if __name__ == "__main__":
    unittest.main()
