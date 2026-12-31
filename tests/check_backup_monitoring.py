import json
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml


def check_inventory(rendered):
    # Includes resources supplied by upstream Applications (e.g. bunkasai-ticket).
    declared = set()
    monitored = set()
    for path in rendered.glob("*.yaml"):
        for obj in yaml.load_all(path.read_text(), Loader=yaml.CBaseLoader):
            if not obj:
                continue
            if obj.get("kind") == "ScheduledBackup":
                declared.add(("cnpg", obj["metadata"]["namespace"], obj["spec"]["cluster"]["name"]))
            if obj.get("kind") == "ReplicationSource":
                declared.add(("volsync", obj["metadata"]["namespace"], obj["metadata"]["name"]))
            if obj.get("kind") == "PrometheusRule":
                for group in obj["spec"]["groups"]:
                    for rule in group["rules"]:
                        if rule.get("record") == "backup:cnpg_expected":
                            monitored.add(("cnpg", rule["labels"]["namespace"], rule["labels"]["cluster"]))
                        if rule.get("record") == "backup:volsync_expected":
                            monitored.add(("volsync", rule["labels"]["obj_namespace"], rule["labels"]["obj_name"]))
    if not declared or declared != monitored:
        raise SystemExit(f"Backup inventory mismatch. Unmonitored {sorted(declared - monitored)}, "
                         f"undeclared {sorted(monitored - declared)}")
    print(f"All {len(declared)} rendered backup targets are monitored.")


def main():
    repository_root = Path(__file__).resolve().parents[1]
    stack = repository_root / "apps/kube-prometheus-stack"
    fixtures = repository_root / "tests/fixtures"
    rules = yaml.safe_load((stack / "backup-prometheus-rules.yaml").read_text())["spec"]
    dashboard = yaml.safe_load((stack / "kubernetes-backup-overview-dashboard.yaml").read_text())
    content = json.loads(dashboard["data"]["kubernetes-backup-overview.json"])
    variables = {v["name"]: v["query"] for v in content["templating"]["list"]}
    assert variables["namespace"] == "label_values(backup:namespace_expected, namespace)"
    queries = {
        (panel["title"], target["refId"]): target["expr"]
        for panel in content["panels"]
        for target in panel["targets"]
    }
    # Parse and evaluate every dashboard target against the same duplicate Pod
    # series. Keep panel assertions tied to the actual Grafana expressions.
    rules["groups"].append({
        "name": "test.dashboard",
        "rules": [
            {
                "record": f"dashboard:test_{index}",
                "expr": expr.replace("$namespace", ".*").replace("$cluster", ".*").replace("$source", ".*"),
            }
            for index, expr in enumerate(queries.values())
        ],
    })
    coverage = yaml.safe_load((fixtures / "backup-coverage.test.yaml").read_text())
    for check in coverage["tests"][0]["promql_expr_test"]:
        if "panel" in check:
            expr = queries[check.pop("panel"), check.pop("target", "A")]
            check["expr"] = (
                expr.replace("$namespace", "monitoring")
                .replace("$cluster", "grafana-postgres")
                .replace("$source", "prometheus-db")
            )

    with tempfile.TemporaryDirectory(prefix="backup-promtool-") as directory:
        for spec, fixture in [
            (rules, coverage),
            (yaml.safe_load((stack / "volsync-prometheus-rules.yaml").read_text())["spec"],
             yaml.safe_load((fixtures / "volsync/alerts.test.yaml").read_text())),
        ]:
            (Path(directory) / "rules.yaml").write_text(yaml.safe_dump(spec, sort_keys=False))
            (Path(directory) / "alerts.test.yaml").write_text(yaml.safe_dump(fixture))
            subprocess.run(["promtool", "check", "rules", "rules.yaml"], cwd=directory, check=True)
            subprocess.run(["promtool", "test", "rules", "alerts.test.yaml"], cwd=directory, check=True)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        check_inventory(Path(sys.argv[1]))
    else:
        main()
