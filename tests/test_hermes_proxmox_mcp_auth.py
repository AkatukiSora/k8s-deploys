from pathlib import Path
import unittest

import yaml


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
APP = REPOSITORY_ROOT / "apps" / "hermes"


def load_resources(path):
    return [
        resource
        for resource in yaml.safe_load_all(path.read_text(encoding="utf-8"))
        if resource
    ]


def resource(path, kind, name):
    return next(
        item
        for item in load_resources(APP / path)
        if item["kind"] == kind and item["metadata"]["name"] == name
    )


class HermesProxmoxMcpAuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.deployment = resource(
            "deployment-proxmox-mcp.yaml", "Deployment", "hermes-proxmox-mcp"
        )
        cls.service = resource(
            "service-proxmox-mcp.yaml", "Service", "hermes-proxmox-mcp"
        )
        cls.service_account = resource(
            "serviceaccount-proxmox-mcp.yaml", "ServiceAccount", "hermes-proxmox-mcp"
        )
        cls.item = resource(
            "onepassworditem-proxmox-mcp-auth.yaml",
            "OnePasswordItem",
            "hermes-proxmox-mcp-auth",
        )
        cls.policies = {
            item["metadata"]["name"]: item
            for item in load_resources(APP / "networkpolicy-proxmox-mcp.yaml")
        }

    def test_kustomization_registers_independent_resources(self):
        kustomization = yaml.safe_load((APP / "kustomization.yaml").read_text(encoding="utf-8"))
        self.assertTrue(
            {
                "onepassworditem-proxmox-mcp-auth.yaml",
                "serviceaccount-proxmox-mcp.yaml",
                "deployment-proxmox-mcp.yaml",
                "service-proxmox-mcp.yaml",
                "networkpolicy-proxmox-mcp.yaml",
            }.issubset(set(kustomization["resources"]))
        )

    def test_deployment_uses_restricted_security_and_bearer_auth(self):
        deployment = self.deployment
        self.assertEqual(deployment["spec"]["replicas"], 1)
        self.assertEqual(
            deployment["spec"]["strategy"],
            {"rollingUpdate": {"maxSurge": 1, "maxUnavailable": 0}, "type": "RollingUpdate"},
        )
        pod = deployment["spec"]["template"]["spec"]
        self.assertEqual(
            deployment["spec"]["selector"]["matchLabels"],
            {
                "app.kubernetes.io/instance": "hermes",
                "app.kubernetes.io/name": "hermes-proxmox-mcp",
            },
        )
        self.assertEqual(pod["serviceAccountName"], "hermes-proxmox-mcp")
        self.assertFalse(pod["automountServiceAccountToken"])
        self.assertEqual(pod["securityContext"], {
            "runAsGroup": 1001,
            "runAsNonRoot": True,
            "runAsUser": 1001,
            "seccompProfile": {"type": "RuntimeDefault"},
        })

        container = pod["containers"][0]
        self.assertEqual(container["name"], "proxmox-mcp")
        self.assertEqual(container["securityContext"], {
            "allowPrivilegeEscalation": False,
            "capabilities": {"drop": ["ALL"]},
            "privileged": False,
            "readOnlyRootFilesystem": True,
            "runAsGroup": 1001,
            "runAsNonRoot": True,
            "runAsUser": 1001,
        })
        sidecar = next(
            item
            for item in resource("deployment.yaml", "Deployment", "hermes")
            ["spec"]["template"]["spec"]["containers"]
            if item["name"] == "proxmox-mcp"
        )
        self.assertEqual(container["image"], sidecar["image"])

        env = {item["name"]: item for item in container["env"]}
        token = env["HERMES_PROXMOX_MCP_TOKEN"]["valueFrom"]["secretKeyRef"]
        self.assertEqual(token, {
            "name": "hermes-proxmox-mcp-auth",
            "key": "token",
            "optional": False,
        })
        names = [item["name"] for item in container["env"]]
        self.assertLess(names.index("HERMES_PROXMOX_MCP_TOKEN"), names.index("MCP_AUTH_TOKENS"))
        self.assertEqual(env["MCP_AUTH_TOKENS"]["value"], "hermes:read:$(HERMES_PROXMOX_MCP_TOKEN)")
        self.assertEqual(env["MCP_HTTP_HOST"]["value"], "0.0.0.0")
        self.assertEqual(env["MCP_HTTP_PORT"]["value"], "8811")
        self.assertEqual(env["PROXMOX_READ_ONLY"]["value"], "true")
        self.assertEqual(env["HOME"]["value"], "/tmp")
        self.assertEqual(env["PYTHONDONTWRITEBYTECODE"]["value"], "1")
        self.assertFalse({"MCP_AUTH_TOKEN", "MCP_AUTH_TOKENS_FILE", "MCP_HTTP_ALLOW_NO_AUTH"} & set(env))

        for probe_name in ("livenessProbe", "readinessProbe"):
            self.assertEqual(container[probe_name]["httpGet"], {"path": "/healthz", "port": "mcp"})
        self.assertEqual(container["resources"], {
            "limits": {"cpu": "250m", "memory": "256Mi"},
            "requests": {"cpu": "10m", "memory": "64Mi"},
        })
        self.assertEqual(container["volumeMounts"], [
            {"mountPath": "/etc/proxmox-ca", "name": "proxmox-ca", "readOnly": True},
            {"mountPath": "/tmp", "name": "proxmox-mcp-tmp"},
        ])
        self.assertIn(
            {"name": "proxmox-ca", "configMap": {"name": "hermes-proxmox-ca", "defaultMode": 292}},
            pod["volumes"],
        )
        self.assertIn(
            {"name": "proxmox-mcp-tmp", "emptyDir": {"medium": "Memory", "sizeLimit": "16Mi"}},
            pod["volumes"],
        )
        self.assertEqual(pod["hostAliases"], [{"ip": "192.168.6.100", "hostnames": ["node1.pve.internal"]}])

    def test_service_and_network_policies_are_scoped_to_the_mcp(self):
        selector = {
            "app.kubernetes.io/instance": "hermes",
            "app.kubernetes.io/name": "hermes-proxmox-mcp",
        }
        self.assertEqual(self.service["spec"]["type"], "ClusterIP")
        self.assertEqual(self.service["spec"]["selector"], selector)
        self.assertEqual(self.service["spec"]["ports"], [
            {"name": "mcp", "port": 8811, "protocol": "TCP", "targetPort": "mcp"}
        ])
        self.assertNotIn("publishNotReadyAddresses", self.service["spec"])
        self.assertEqual(set(self.policies), {
            "allow-proxmox-mcp-from-hermes",
            "allow-hermes-to-proxmox-mcp",
            "allow-proxmox-mcp-api-egress",
        })
        ingress = self.policies["allow-proxmox-mcp-from-hermes"]["spec"]
        self.assertEqual(ingress["podSelector"]["matchLabels"], selector)
        self.assertEqual(ingress["ingress"], [{
            "from": [{"podSelector": {"matchLabels": {
                "app.kubernetes.io/instance": "hermes",
                "app.kubernetes.io/name": "hermes",
            }}}],
            "ports": [{"protocol": "TCP", "port": 8811}],
        }])
        hermes_egress = self.policies["allow-hermes-to-proxmox-mcp"]["spec"]
        self.assertEqual(hermes_egress["podSelector"]["matchLabels"], {
            "app.kubernetes.io/instance": "hermes",
            "app.kubernetes.io/name": "hermes",
        })
        self.assertEqual(hermes_egress["egress"], [{
            "to": [{"podSelector": {"matchLabels": selector}}],
            "ports": [{"protocol": "TCP", "port": 8811}],
        }])
        api_egress = self.policies["allow-proxmox-mcp-api-egress"]["spec"]
        self.assertEqual(api_egress["podSelector"]["matchLabels"], selector)
        self.assertEqual(api_egress["egress"], [{
            "to": [{"ipBlock": {"cidr": "192.168.6.100/32"}}],
            "ports": [{"protocol": "TCP", "port": 8006}],
        }])

    def test_secret_source_is_uuid_pinned_and_does_not_embed_values(self):
        item = self.item
        self.assertEqual(item["metadata"]["annotations"], {
            "argocd.argoproj.io/sync-wave": "-2",
            "operator.1password.io/auto-restart": "false",
        })
        self.assertEqual(
            item["spec"]["itemPath"],
            "vaults/ehfcjhym4ifnf5qu634gng55mi/items/5degvfwa4d5ronr4jayapbzcze",
        )
        self.assertNotIn("data", item)
        self.assertNotIn("stringData", item)
        self.assertEqual(self.service_account["automountServiceAccountToken"], False)


if __name__ == "__main__":
    unittest.main()
