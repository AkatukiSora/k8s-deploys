"""Match one paused restore plan to a Restic catalog and a live VolSync destination."""

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import yaml


def verify(destination, snapshots, expected, result, *, after):
    if not re.fullmatch("[0-9a-f]{64}", expected):
        raise ValueError("Supply the full snapshot ID recorded for this volume")
    spec = destination["spec"]
    if destination["kind"] != "ReplicationDestination" or spec["paused"] is not True:
        raise ValueError("Supply the original paused ReplicationDestination plan")
    # VolSync 0.16 selects /data snapshots at whole-second resolution and
    # reports only a short ID. Refuse ambiguous selections before unpausing.
    limit = datetime.fromisoformat(spec["restic"]["restoreAsOf"])
    candidates = []
    for snapshot in snapshots:
        if snapshot["paths"] != ["/data"]:
            raise ValueError("Check the repository and paths before restoring")
        recorded = datetime.fromisoformat(snapshot["time"]).replace(microsecond=0)
        if recorded <= limit:
            candidates.append((recorded, snapshot["id"]))
    if not candidates:
        raise ValueError("No eligible snapshot at the requested time")
    latest = max(candidates)[0]
    if [sid for time, sid in candidates if time == latest] != [expected]:
        raise ValueError("The recovery time does not uniquely select the expected snapshot")
    if sum(s["id"].startswith(expected[:8]) for s in snapshots) != 1:
        raise ValueError("Ambiguous short snapshot ID")
    actual = result["spec"]
    if (any(result["metadata"][k] != destination["metadata"][k] for k in ("namespace", "name")) or
            any(actual["restic"][k] != spec["restic"][k] for k in ("repository", "destinationPVC", "restoreAsOf")) or
            actual["restic"].get("previous") or actual["trigger"]["manual"] != spec["trigger"]["manual"]):
        raise ValueError("The live destination does not match the selected plan")
    status = result.get("status", {})
    if not after:
        if not actual.get("paused") or status.get("lastManualSync"):
            raise ValueError("Expected a new paused destination")
        return
    mover = status.get("latestMoverStatus", {})
    if (status.get("lastManualSync") != spec["trigger"]["manual"] or mover.get("result") != "Successful" or
            status.get("latestImage", {}).get("name") != spec["restic"]["destinationPVC"] or
            not any(c["type"] == "Synchronizing" and c["status"] == "False" for c in status.get("conditions", []))):
        raise ValueError("Restore is incomplete or failed")
    # A zero-exit mover also reports Successful when no snapshots qualify.
    if re.findall(r"^restoring snapshot ([0-9a-f]{8}) ", mover.get("logs", ""), re.MULTILINE) != [expected[:8]]:
        raise ValueError("No evidence that VolSync restored the expected snapshot. Keep the workload stopped")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["before", "after"], help="Read kubectl get ... -o json from stdin")
    parser.add_argument("destination", type=Path)
    parser.add_argument("catalog", type=Path, help="Output of restic snapshots --json")
    parser.add_argument("snapshot", help="Full snapshot ID chosen before recovery")
    args = parser.parse_args()
    verify(yaml.safe_load(args.destination.read_text()), json.loads(args.catalog.read_text()), args.snapshot,
           json.load(sys.stdin), after=args.phase == "after")
    print("Restore status matches. Verify the files." if args.phase == "after" else "Catalog and destination match.")
