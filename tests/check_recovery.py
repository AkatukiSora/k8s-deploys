"""Exercise disaster recovery against the same Helm and Kustomize output as CI."""

import sys
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from recovery.prepare import prepare


def main(rendered):
    points = yaml.safe_load((Path(__file__).resolve().parents[1] / "recovery/points.example.yaml").read_text())
    points["run"] = "ci-dry-run"
    for group in ("postgres", "volumes"):
        for index, name in enumerate(points[group]):
            points[group][name] = f"2026-01-01T00:{index:02d}:00Z"

    plan = prepare(rendered, points)
    assert {obj["kind"] for obj in plan.values()} == {
        "OnePasswordItem", "ObjectStore", "ImageCatalog", "Cluster", "PersistentVolumeClaim",
        "ReplicationDestination",
    }
    for name, timestamp in points["volumes"].items():
        destination = plan[f"destinations/{name}"]
        claim = plan[f"claims/{name}"]
        spec = destination["spec"]
        assert spec["paused"] is True and spec["trigger"] == {"manual": points["run"]}
        assert spec["restic"]["restoreAsOf"] == timestamp and spec["restic"]["copyMethod"] == "Direct"
        assert spec["restic"]["destinationPVC"] == claim["metadata"]["name"]
        assert destination["metadata"]["namespace"] == claim["metadata"]["namespace"]
    for name, timestamp in points["postgres"].items():
        cluster = plan[f"postgres/{name}"]["spec"]
        archive = plan[f"archives/{name}"]
        assert "plugins" not in cluster and "retentionPolicy" not in archive["spec"]
        assert set(cluster["bootstrap"]) == {"recovery"}
        assert cluster["bootstrap"]["recovery"]["recoveryTarget"]["targetTime"] == timestamp
        source, = cluster["externalClusters"]
        assert source["name"] == cluster["bootstrap"]["recovery"]["source"]
        assert source["plugin"]["parameters"]["barmanObjectName"] == archive["metadata"]["name"]
        assert source["plugin"]["parameters"]["serverName"] == name
    assert plan["postgres/nextcloud-postgres"]["spec"]["bootstrap"]["recovery"]["database"] == "nextcloud"
    assert plan["postgres/personal-os-postgres"]["spec"]["bootstrap"]["recovery"]["owner"] == "personal_os_migrator"
    assert plan["claims/nextcloud-data"]["spec"]["accessModes"] == ["ReadWriteMany"]

    deferred = prepare(rendered, points | {"volumes": points["volumes"] | {"vikunja-data": "empty-if-unreferenced"}})
    assert plan.keys() - deferred.keys() == {"destinations/vikunja-data"}
    assert deferred["claims/vikunja-data"] == plan["claims/vikunja-data"]

    check = unittest.TestCase()
    for invalid, error in [
        ({"run": None}, "run ID"),
        ({"excludedPostgres": []}, "without scheduled backups"),
        ({"volumes": {}}, "Check volumes"),
        ({"volumes": points["volumes"] | {"nextcloud-data": "empty-if-unreferenced"}}, "UTC recovery time"),
        ({"postgres": points["postgres"] | {"nextcloud-postgres": None}}, "UTC recovery time"),
        ({"volumes": points["volumes"] | {"hermes-data": "2999-01-01T00:00:00Z"}}, "in the future"),
    ]:
        with check.assertRaisesRegex(ValueError, error):
            prepare(rendered, points | invalid)
    print(f"Verified {len(plan)} offline recovery objects.")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
