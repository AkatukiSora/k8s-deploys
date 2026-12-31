import unittest

from recovery.check_restic import verify


class ResticRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.destination = {
            "kind": "ReplicationDestination", "metadata": {"namespace": "hermes", "name": "restore-hermes-data"},
            "spec": {
                "paused": True, "trigger": {"manual": "test-run"},
                "restic": {"destinationPVC": "hermes-data", "repository": "volsync-restic-hermes-data",
                           "restoreAsOf": "2026-12-31T13:14:58Z"},
            },
        }
        self.selected = "8024a360" + "1" * 56
        self.snapshots = [
            {"time": "2026-12-31T13:15:16.241849391Z", "id": "2" * 64, "paths": ["/data"]},
            {"time": "2026-12-31T13:10:15.823631513Z", "id": self.selected, "paths": ["/data"]},
        ]
        self.status = {
            "lastManualSync": "test-run", "latestImage": {"name": "hermes-data"},
            "conditions": [{"type": "Synchronizing", "status": "False"}],
            "latestMoverStatus": {
                "result": "Successful",
                "logs": "restoring snapshot 8024a360 of [/data] at 2026-12-31 13:10:15 +0000 UTC by @volsync to .\n"
                        "Restic completed in 6s\n",
            },
        }

    def test_historical_snapshot_and_restore_status(self):
        verify(self.destination, self.snapshots, self.selected, self.destination, after=False)
        actual = self.destination | {"spec": self.destination["spec"] | {"paused": False}, "status": self.status}
        verify(self.destination, self.snapshots, self.selected, actual, after=True)
        with self.assertRaisesRegex(ValueError, "new paused"):
            verify(self.destination, self.snapshots, self.selected, actual, after=False)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            verify(self.destination, self.snapshots, self.selected, actual | {"status": {}}, after=True)
        with self.assertRaisesRegex(ValueError, "does not match"):
            wrong = actual | {"metadata": {"namespace": "other", "name": "restore-hermes-data"}}
            verify(self.destination, self.snapshots, self.selected, wrong, after=False)

    def test_missing_wrong_or_ambiguous_recovery_point(self):
        with self.assertRaisesRegex(ValueError, "No eligible"):
            verify(self.destination, self.snapshots[:1], self.selected, self.destination, after=False)
        with self.assertRaisesRegex(ValueError, "uniquely select"):
            verify(self.destination, self.snapshots, self.snapshots[0]["id"], self.destination, after=False)
        same_second = {"time": "2026-12-31T13:10:15.90Z", "id": "3" * 64, "paths": ["/data"]}
        with self.assertRaisesRegex(ValueError, "uniquely select"):
            verify(self.destination, [*self.snapshots, same_second], self.selected, self.destination, after=False)

    def test_successful_without_the_expected_snapshot_is_not_enough(self):
        for logs in ["No eligible snapshots found\n=== No data will be restored ===\nRestic completed in 1s",
                     "restoring snapshot 22222222 of [/data] at 2026-12-31 13:15:16 +0000 UTC by @volsync to .", ""]:
            self.status["latestMoverStatus"]["logs"] = logs
            with self.assertRaisesRegex(ValueError, "No evidence"):
                actual = self.destination | {"status": self.status}
                verify(self.destination, self.snapshots, self.selected, actual, after=True)
