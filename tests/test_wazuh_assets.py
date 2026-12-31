"""Guards for the Wazuh design assets: detection-only, and nothing auto-deployed."""

import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WAZUH = ROOT / "wazuh"


class WazuhAssets(unittest.TestCase):
    def test_agent_active_response_is_disabled(self):
        tree = ET.parse(WAZUH / "server/agent-ossec-active-response.xml.example")
        self.assertEqual(tree.findtext("./active-response/disabled"), "yes")

    def test_manager_serves_only_5x_agents(self):
        tree = ET.parse(WAZUH / "server/manager-overrides.xml.example")
        self.assertEqual(tree.findtext("./remote/legacy/enabled"), "no")

    def test_firewall_keeps_legacy_and_indexer_ports_closed(self):
        rules = (WAZUH / "server/nftables-wazuh.conf").read_text()
        accepted = set(re.findall(r"dport (\d+) .*accept", rules))
        self.assertTrue({"1517", "443", "55000"} <= accepted)
        self.assertFalse({"1514", "1515", "9200", "1516"} & accepted)
        self.assertIn("policy drop", rules)

    def test_vm_is_protected_and_has_no_embedded_secret(self):
        main = (ROOT / "terraform/wazuh-proxmox/main.tf").read_text()
        self.assertIn("protection      = true", main)
        for path in (ROOT / "terraform/wazuh-proxmox").glob("*.tf*"):
            self.assertIsNone(re.search(r"(?i)(api_token|password)\s*=\s*\"", path.read_text()), path)

    def test_nothing_is_wired_into_gitops_sync_paths(self):
        synced = [ROOT / "installs", ROOT / "apps", ROOT / "talos/patches"]
        for base in synced:
            for path in base.rglob("*"):
                if path.is_file():
                    self.assertNotIn("wazuh", path.read_text(errors="ignore").lower(), path)

    def test_drafts_carry_the_not_applied_marker(self):
        for path in (WAZUH / "drafts").glob("*"):
            self.assertIn("DRAFT - not applied", path.read_text(), path)


if __name__ == "__main__":
    unittest.main()
