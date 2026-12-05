"""Validate the managed approval overlay; never execute fixture commands.

Approvals are off, so the only gate is the `approvals.deny` glob floors. This
checks that the overlay keeps that shape, that every floor fixture is matched
by a glob and no other fixture is, and that the rendered ConfigMap and the
Pod-template checksum match config.yaml.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import yaml

HERE = Path(__file__).resolve().parent


def main():
    if not __debug__:
        raise SystemExit("Validation requires assertions enabled; do not use Python -O/PYTHONOPTIMIZE.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=Path("/opt/hermes"))
    parser.add_argument("--kubectl", default="/opt/kubernetes-bin/kubectl")
    args = parser.parse_args()
    os.environ["HERMES_MANAGED_DIR"] = str(HERE)
    sys.path.insert(0, str(args.runtime))
    logging.disable(logging.CRITICAL)

    source = (HERE / "config.yaml").read_text()
    config = yaml.safe_load(source)
    approvals = config["approvals"]
    assert approvals["mode"] == "off", 'approvals.mode must be the string "off"'
    for key in ("cron_mode", "single_query_mode", "unattended_mode"):
        assert approvals[key] == "approve", f"approvals.{key} must be approve"
    for key in ("mcp_reload_confirm", "destructive_slash_confirm"):
        assert approvals[key] is False, f"approvals.{key} must be false"
    assert "timeout" not in approvals, "approvals.timeout must stay at the 300 s default"
    assert config["mcp_servers"]["proxmox"]["trust"] == "full"
    assert config["memory"]["write_approval"] is False
    assert set(approvals) == {"mode", "cron_mode", "single_query_mode", "unattended_mode",
                              "mcp_reload_confirm", "destructive_slash_confirm", "deny"}
    assert approvals["deny"] and all(isinstance(p, str) and p.strip() for p in approvals["deny"])

    fixtures = json.loads((HERE / "approval-floor-fixtures.json").read_text())
    assert len({f["id"] for f in fixtures}) == len(fixtures), "Duplicate fixture IDs"
    from tools import approval_floors as floors

    with patch.object(floors._ctx, "_get_approval_config", return_value=approvals):
        for fixture in fixtures:
            matched = floors._match_user_deny_rule(fixture["command"])
            if fixture["floor"]:
                assert matched, f"deny floor missing for {fixture['id']}"
            else:
                assert not matched, f"deny floor blocks {fixture['id']}: {matched}"

    rendered = subprocess.run(
        [args.kubectl, "kustomize", str(HERE)], check=True, text=True, capture_output=True,
    ).stdout
    docs = list(yaml.safe_load_all(rendered))
    cm = next(d for d in docs if d["kind"] == "ConfigMap" and d["metadata"]["name"] == "hermes-config")
    deploy = next(d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "hermes")
    annotation = "checksum/hermes-config"
    expected = hashlib.sha256((HERE / "config.yaml").read_bytes()).hexdigest()
    declared = yaml.safe_load((HERE / "deployment.yaml").read_text())
    assert cm["data"]["config.yaml"] == source, "Rendered ConfigMap byte mismatch"
    assert declared["spec"]["template"]["metadata"]["annotations"][annotation] == expected
    assert deploy["spec"]["template"]["metadata"]["annotations"][annotation] == expected
    print(json.dumps({"config_sha256": expected, "floor_fixtures": sum(f["floor"] for f in fixtures),
                      "passthrough_fixtures": sum(not f["floor"] for f in fixtures)}, indent=2))


if __name__ == "__main__":
    main()
