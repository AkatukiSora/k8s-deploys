import json
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
KYVERNO = ROOT / "tests" / "kyverno"
CEL_POLICIES = KYVERNO / "cel" / "policies"

EXPECTED_POLICY_KINDS = {
    "audit-disallow-host-namespaces.yaml": "ValidatingPolicy",
    "audit-disallow-latest-tag.yaml": "ValidatingPolicy",
    "audit-disallow-privileged.yaml": "ValidatingPolicy",
    "audit-require-drop-capabilities.yaml": "ValidatingPolicy",
    "audit-require-requests-limits.yaml": "ValidatingPolicy",
    "audit-require-run-as-non-root.yaml": "ValidatingPolicy",
    "audit-restrict-automount-serviceaccount-token.yaml": "ValidatingPolicy",
    "coder-worker-sandbox.yaml": "ValidatingPolicy",
    "coder-worker-sandbox-mutate.yaml": "MutatingPolicy",
    "deny-kube-router-service-proxy.yaml": "ValidatingPolicy",
}


class KyvernoMigrationTests(unittest.TestCase):
    def test_candidate_inventory_is_fixed_and_test_only(self):
        actual_files = {path.name for path in CEL_POLICIES.glob("*.yaml")}
        self.assertEqual(actual_files, set(EXPECTED_POLICY_KINDS))

        for filename, expected_kind in EXPECTED_POLICY_KINDS.items():
            policy = (CEL_POLICIES / filename).read_text(encoding="utf-8")
            self.assertIn("apiVersion: policies.kyverno.io/v1", policy)
            self.assertRegex(policy, rf"(?m)^kind: {expected_kind}$")

        production_roots = [ROOT / "apps", ROOT / "installs", ROOT / ".github"]
        references = []
        for base in production_roots:
            for path in base.rglob("*"):
                if path.is_file() and path.suffix in {".yaml", ".yml", ".json", ".py", ".sh"}:
                    if "tests/kyverno/cel" in path.read_text(encoding="utf-8", errors="replace"):
                        references.append(str(path.relative_to(ROOT)))
        self.assertEqual(references, [])

    def test_legacy_and_cel_cli_inputs_share_real_synthetic_fixtures(self):
        fixture_names = {
            "audit-disallow-host-namespaces.yaml",
            "audit-disallow-latest-tag.yaml",
            "audit-disallow-privileged.yaml",
            "audit-require-drop-capabilities.yaml",
            "audit-require-requests-limits.yaml",
            "audit-require-run-as-non-root.yaml",
            "audit-restrict-automount-serviceaccount-token.yaml",
            "coder-worker-sandbox.yaml",
            "deny-kube-router-service-proxy.yaml",
        }
        fixtures = KYVERNO / "e2e" / "fixtures"
        for name in fixture_names:
            self.assertTrue((fixtures / name).is_file(), name)
            for tree in ("legacy", "cel"):
                suite = KYVERNO / tree / "tests" / name.removesuffix(".yaml") / "kyverno-test.yaml"
                self.assertTrue(suite.is_file(), name)
                content = suite.read_text(encoding="utf-8")
                policy_section = content.split("resources:", 1)[0]
                for relative in re.findall(r"(?m)^  - (.+\.yaml)$", policy_section):
                    self.assertTrue((suite.parent / relative).resolve().is_file(), relative)
                resources_section = content.split("resources:\n", 1)[1].split("\nresults:", 1)[0]
                for relative in re.findall(r"(?m)^  - (.+\.yaml)$", resources_section):
                    self.assertTrue((suite.parent / relative).resolve().is_file(), relative)

    def test_candidate_scope_is_exact_for_operations_namespaces_and_autogen(self):
        controllers = (
            "daemonsets", "deployments", "jobs", "replicasets",
            "replicationcontrollers", "statefulsets", "cronjobs",
        )
        audit_files = [name for name in EXPECTED_POLICY_KINDS if name.startswith("audit-")]
        expected_namespaces = {
            "kube-system", "kube-public", "kube-node-lease", "argocd",
            "monitoring", "kyverno", "trivy-system",
        }
        for filename in audit_files:
            policy = (CEL_POLICIES / filename).read_text(encoding="utf-8")
            operations = re.findall(r"(?m)^        operations: \[([^\]]+)\]$", policy)
            self.assertEqual(operations, ["CREATE, UPDATE"], filename)
            self.assertRegex(policy, r"(?m)^        resources: \[pods\]$")
            self.assertIn("background:\n      enabled: true", policy)
            condition = policy.split("  validations:", 1)[0]
            names = set(re.findall(r"'([^']+)'", condition))
            self.assertEqual(names, expected_namespaces, filename)
            controller_block = policy.split("controllers:\n", 1)[1].split("\n  matchConstraints:", 1)[0]
            actual_controllers = re.findall(r"(?m)^        - ([a-z]+)$", controller_block)
            self.assertEqual(actual_controllers, list(controllers), filename)

        for filename in ("coder-worker-sandbox.yaml", "coder-worker-sandbox-mutate.yaml"):
            policy = (CEL_POLICIES / filename).read_text(encoding="utf-8")
            operations = re.findall(r"(?m)^        operations: \[([^\]]+)\]$", policy)
            self.assertEqual(operations, ["CREATE, UPDATE"], filename)
            self.assertRegex(policy, r"(?m)^        resources: \[pods\]$")
            self.assertIn("request.namespace == 'coder-worker'", policy)
            self.assertIn("object.metadata.namespace == 'coder-worker'", policy)
            controller_block = policy.split("controllers:\n", 1)[1].split("\n  matchConstraints:", 1)[0]
            actual_controllers = re.findall(r"(?m)^        - ([a-z]+)$", controller_block)
            self.assertEqual(actual_controllers, list(controllers), filename)

        coder_validation = (CEL_POLICIES / "coder-worker-sandbox.yaml").read_text(encoding="utf-8")
        coder_mutation = (CEL_POLICIES / "coder-worker-sandbox-mutate.yaml").read_text(encoding="utf-8")
        self.assertIn("object.spec.?initContainers.orValue([]).all", coder_validation)
        self.assertIn("object.spec.containers.all", coder_validation)
        self.assertNotIn("ephemeralContainers", coder_validation)
        self.assertIn("!has(object.spec.securityContext)", coder_mutation)
        self.assertIn("!has(object.spec.securityContext.seccompProfile)", coder_mutation)
        postmutation_fixture = (KYVERNO / "e2e" / "fixtures" / "coder-worker-sandbox-postmutation.yaml").read_text(encoding="utf-8")
        self.assertIn("name: coder-ephemeral-out-of-scope", postmutation_fixture)
        self.assertIn("ephemeralContainers:", postmutation_fixture)

        deny = (CEL_POLICIES / "deny-kube-router-service-proxy.yaml").read_text(encoding="utf-8")
        self.assertIn("apiGroups: [apps]", deny)
        self.assertIn("apiVersions: [v1]", deny)
        operations = re.findall(r"(?m)^        operations: \[([^\]]+)\]$", deny)
        self.assertEqual(operations, ["CREATE, UPDATE"])
        self.assertRegex(deny, r"(?m)^        resources: \[daemonsets\]$")
        self.assertNotIn("autogen:", deny)
        self.assertIn("object.metadata.namespace == 'kube-system'", deny)
        self.assertIn("object.metadata.name == 'kube-router'", deny)

    def test_old_object_transition_inputs_are_complete_and_not_claimed_as_pass(self):
        path = KYVERNO / "e2e" / "fixtures" / "update-transitions.json"
        cases = json.loads(path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(cases), 5)
        by_name = {case["name"]: case for case in cases}
        self.assertEqual(len(by_name), len(cases))
        for case in cases:
            self.assertIn(case["operation"], {"CREATE", "UPDATE"})
            self.assertIn("object", case)
            self.assertIn("expectedStatus", case)
            self.assertIn(case["expectedStatus"], {"oracle-required"})
            if case["operation"] == "UPDATE":
                self.assertIn("oldObject", case)
                self.assertIn("oldObject", case["request"]["request"])
                self.assertIn("object", case["request"]["request"])
                self.assertEqual(case["object"], case["request"]["request"]["object"])
                self.assertEqual(case["oldObject"], case["request"]["request"]["oldObject"])
            self.assertEqual(case["request"]["request"]["operation"], case["operation"])

        self.assertTrue(all(case["expectedStatus"] == "oracle-required" for case in cases))

    def test_mutation_order_fixture_compares_both_orders_and_is_idempotent(self):
        path = KYVERNO / "e2e" / "fixtures" / "mutation-order.json"
        cases = json.loads(path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(cases), 2)
        for case in cases:
            self.assertEqual(
                case["legacyThenCel"]["expected"],
                case["celThenLegacy"]["expected"],
                case["name"],
            )
            self.assertEqual(
                case["legacyThenCel"]["expected"],
                case["legacyThenCel"]["expectedAfterSecondInvocation"],
                case["name"],
            )
            self.assertEqual(
                case["legacyThenCel"]["expected"],
                case["celThenLegacy"]["expectedAfterSecondInvocation"],
                case["name"],
            )

    def test_runbook_keeps_release_gates_separate_from_static_preparation(self):
        runbook = (KYVERNO / "README.md").read_text(encoding="utf-8")
        for stage in ("S0", "S1", "S2", "S3", "S4", "S5"):
            self.assertRegex(runbook, rf"(?m)^#{{2,3}} .*{stage}")
        for blocker in (
            "allowExistingViolations",
            "UpdateRequest",
            "ReplicationController",
            "isolated",
            "release blocker",
        ):
            self.assertIn(blocker, runbook)
        self.assertIn("P0", runbook)
        self.assertIn("P1a", runbook)
        self.assertIn("P1b", runbook)
        self.assertIn("P2", runbook)
        self.assertIn("P3", runbook)


if __name__ == "__main__":
    unittest.main()
