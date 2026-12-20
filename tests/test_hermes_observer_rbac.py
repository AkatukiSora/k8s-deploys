from collections import Counter
from pathlib import Path
import unittest

import yaml


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
RBAC_MANIFEST = REPOSITORY_ROOT / "apps" / "hermes" / "rbac-k8s-observer.yaml"

EXPECTED_SCOPE = {
    "admissionregistration.k8s.io": {
        "validatingwebhookconfigurations": "cluster",
        "mutatingwebhookconfigurations": "cluster",
        "validatingadmissionpolicies": "cluster",
        "validatingadmissionpolicybindings": "cluster",
        "mutatingadmissionpolicies": "cluster",
        "mutatingadmissionpolicybindings": "cluster",
    },
    "policies.kyverno.io": {
        "validatingpolicies": "cluster",
        "namespacedvalidatingpolicies": "namespaced",
        "mutatingpolicies": "cluster",
        "namespacedmutatingpolicies": "namespaced",
        "generatingpolicies": "cluster",
        "namespacedgeneratingpolicies": "namespaced",
        "deletingpolicies": "cluster",
        "namespaceddeletingpolicies": "namespaced",
        "imagevalidatingpolicies": "cluster",
        "namespacedimagevalidatingpolicies": "namespaced",
        "policyexceptions": "namespaced",
    },
    "kyverno.io": {
        "policyexceptions": "namespaced",
        "cleanuppolicies": "namespaced",
        "clustercleanuppolicies": "cluster",
    },
}

# Existing base permissions are an explicit semantic baseline, not a Git-history lookup.
APPROVED_EXISTING_RULES = {
    "": (
        (
            (
                "configmaps",
                "events",
                "limitranges",
                "namespaces",
                "nodes",
                "persistentvolumeclaims",
                "persistentvolumes",
                "pods",
                "resourcequotas",
                "services",
            ),
            ("get", "list", "watch"),
        ),
        (("pods/log",), ("get",)),
    ),
    "apps": (
        (("daemonsets", "deployments", "replicasets", "statefulsets"), ("get", "list", "watch")),
    ),
    "autoscaling": ((("horizontalpodautoscalers",), ("get", "list", "watch")),),
    "batch": ((("cronjobs", "jobs"), ("get", "list", "watch")),),
    "discovery.k8s.io": ((("endpointslices",), ("get", "list", "watch")),),
    "events.k8s.io": ((("events",), ("get", "list", "watch")),),
    "metrics.k8s.io": ((("nodes", "pods"), ("get", "list")),),
    "networking.k8s.io": (
        (("ingresses", "networkpolicies"), ("get", "list", "watch")),
    ),
    "policy": ((("poddisruptionbudgets",), ("get", "list", "watch")),),
    "storage.k8s.io": ((("storageclasses", "volumeattachments"), ("get", "list", "watch")),),
    "apiextensions.k8s.io": ((("customresourcedefinitions",), ("get", "list")),),
    "argoproj.io": (
        (("applications", "applicationsets", "appprojects"), ("get", "list", "watch")),
    ),
    "postgresql.cnpg.io": (
        (
            ("backups", "clusters", "databases", "poolers", "scheduledbackups"),
            ("get", "list", "watch"),
        ),
    ),
    "barmancloud.cnpg.io": ((("objectstores",), ("get", "list", "watch")),),
    "ceph.rook.io": (
        (
            ("cephblockpools", "cephclusters", "cephfilesystems", "cephobjectstores"),
            ("get", "list", "watch"),
        ),
    ),
    "kyverno.io": ((("clusterpolicies", "policies"), ("get", "list", "watch")),),
    "wgpolicyk8s.io": ((("clusterpolicyreports", "policyreports"), ("get", "list", "watch")),),
    "metallb.io": (
        (
            ("bgpadvertisements", "bgppeers", "ipaddresspools", "l2advertisements"),
            ("get", "list", "watch"),
        ),
    ),
    "monitoring.coreos.com": (
        (("podmonitors", "prometheusrules", "servicemonitors"), ("get", "list", "watch")),
    ),
    "volsync.backube": (
        (("replicationdestinations", "replicationsources"), ("get", "list", "watch")),
    ),
    "cilium.io": (
        (
            (
                "ciliumclusterwidenetworkpolicies",
                "ciliumendpoints",
                "ciliumidentities",
                "ciliumnetworkpolicies",
                "ciliumnodes",
            ),
            ("get", "list", "watch"),
        ),
    ),
    "aquasecurity.github.io": (
        (("exposedsecretreports", "vulnerabilityreports"), ("get", "list", "watch")),
    ),
}


def load_manifest():
    return [
        resource
        for resource in yaml.safe_load_all(RBAC_MANIFEST.read_text(encoding="utf-8"))
        if resource
    ]


def permission_tuples(rules):
    return Counter(
        (api_group, resource, verb)
        for rule in rules
        for api_group in rule.get("apiGroups", [])
        for resource in rule.get("resources", [])
        for verb in rule.get("verbs", [])
    )


def expected_permission_tuples():
    expected = Counter(
        (api_group, resource, verb)
        for api_group, rules in APPROVED_EXISTING_RULES.items()
        for resources, verbs in rules
        for resource in resources
        for verb in verbs
    )
    expected.update(
        (api_group, resource, verb)
        for api_group, resources in EXPECTED_SCOPE.items()
        for resource in resources
        for verb in ("get", "list")
    )
    return expected


class HermesObserverRbacTests(unittest.TestCase):
    def test_grants_only_approved_kyverno_configuration_reads(self):
        objects = load_manifest()
        role = next(
            item
            for item in objects
            if item["kind"] == "ClusterRole"
            and item["metadata"]["name"] == "hermes-k8s-observer"
        )
        expected_target = Counter(
            (api_group, resource, verb, scope)
            for api_group, resources in EXPECTED_SCOPE.items()
            for resource, scope in resources.items()
            for verb in ("get", "list")
        )
        actual = permission_tuples(role["rules"])
        target_resources = {
            (api_group, resource)
            for api_group, resources in EXPECTED_SCOPE.items()
            for resource in resources
        }
        actual_target = Counter(
            {
                (*permission, EXPECTED_SCOPE[permission[0]][permission[1]]): count
                for permission, count in actual.items()
                if permission[:2] in target_resources
            }
        )

        self.assertEqual(permission_tuples(role["rules"]), expected_permission_tuples())
        self.assertEqual(actual_target, expected_target)
        self.assertNotIn("aggregationRule", role)

        target_rules = [
            rule
            for rule in role["rules"]
            if any(
                (api_group, resource) in target_resources
                for api_group in rule.get("apiGroups", [])
                for resource in rule.get("resources", [])
            )
        ]
        self.assertEqual(len(target_rules), len(EXPECTED_SCOPE))
        for rule in role["rules"]:
            self.assertNotIn("nonResourceURLs", rule)
            self.assertNotIn("resourceNames", rule)
            self.assertNotIn("*", set(rule.get("apiGroups", [])) | set(rule.get("resources", [])))
        for rule in target_rules:
            api_groups = set(rule["apiGroups"])
            resources = set(rule["resources"])
            self.assertEqual(len(api_groups), 1)
            api_group = next(iter(api_groups))
            self.assertEqual(resources, set(EXPECTED_SCOPE[api_group]))
            self.assertEqual(set(rule["verbs"]), {"get", "list"})
            self.assertNotIn("resourceNames", rule)
            self.assertNotIn("nonResourceURLs", rule)
            self.assertNotIn("*", api_groups | resources)
            self.assertTrue(all("/" not in resource for resource in resources))

    def test_binding_targets_the_existing_hermes_service_account(self):
        binding = next(
            item
            for item in load_manifest()
            if item["kind"] == "ClusterRoleBinding"
            and item["metadata"]["name"] == "hermes-k8s-observer"
        )

        self.assertEqual(
            binding["roleRef"],
            {
                "apiGroup": "rbac.authorization.k8s.io",
                "kind": "ClusterRole",
                "name": "hermes-k8s-observer",
            },
        )
        self.assertEqual(
            binding["subjects"],
            [{"kind": "ServiceAccount", "name": "hermes", "namespace": "hermes"}],
        )

    def test_preserves_legacy_policy_and_pod_log_observation(self):
        role = next(
            item
            for item in load_manifest()
            if item["kind"] == "ClusterRole"
            and item["metadata"]["name"] == "hermes-k8s-observer"
        )
        permissions = set(permission_tuples(role["rules"]))

        self.assertTrue(
            {
                ("kyverno.io", "clusterpolicies", "get"),
                ("kyverno.io", "clusterpolicies", "list"),
                ("kyverno.io", "clusterpolicies", "watch"),
                ("kyverno.io", "policies", "get"),
                ("kyverno.io", "policies", "list"),
                ("kyverno.io", "policies", "watch"),
                ("", "pods/log", "get"),
            }
            <= permissions
        )

    def test_keeps_sensitive_and_execution_resources_denied(self):
        role = next(
            item
            for item in load_manifest()
            if item["kind"] == "ClusterRole"
            and item["metadata"]["name"] == "hermes-k8s-observer"
        )
        permissions = set(permission_tuples(role["rules"]))
        denied = {
            ("kyverno.io", "updaterequests", verb)
            for verb in ("get", "list", "watch")
        } | {
            ("kyverno.io", "globalcontextentries", verb)
            for verb in ("get", "list", "watch")
        } | {
            ("", "secrets", verb) for verb in ("get", "list", "watch")
        } | {
            ("", "replicationcontrollers", verb)
            for verb in ("get", "list", "watch")
        } | {
            ("rbac.authorization.k8s.io", resource, verb)
            for resource in ("roles", "rolebindings", "clusterroles", "clusterrolebindings")
            for verb in ("get", "list", "watch")
        } | {
            ("onepassword.com", "onepassworditems", verb)
            for verb in ("get", "list", "watch")
        } | {
            ("", resource, verb)
            for resource, verb in (
                ("pods/exec", "create"),
                ("pods/attach", "create"),
                ("pods/portforward", "create"),
                ("pods/proxy", "get"),
                ("serviceaccounts/token", "create"),
            )
        }

        self.assertTrue(denied.isdisjoint(permissions))
        self.assertTrue(
            {
                verb
                for rule in role["rules"]
                for verb in rule.get("verbs", [])
            }
            <= {"get", "list", "watch"}
        )
        self.assertTrue(
            all(
                "*" not in set(rule.get("apiGroups", []))
                | set(rule.get("resources", []))
                for rule in role["rules"]
            )
        )


if __name__ == "__main__":
    unittest.main()
