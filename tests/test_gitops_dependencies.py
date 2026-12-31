import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".github/scripts"))
from check_dependencies import api_scopes, check


class DependenciesTest(unittest.TestCase):
    def test_only_served_versions_are_available(self):
        crd = yaml.safe_load("""
spec:
  group: example.org
  scope: Namespaced
  names: {kind: Widget}
  versions:
    - {name: v1beta1, served: false}
    - {name: v1, served: true, schema: {openAPIV3Schema: {type: object}}}
""")
        with tempfile.TemporaryDirectory() as directory:
            schemas = Path(directory) / "schemas"
            scopes = api_scopes({"paths": {}, "definitions": {}}, [crd], schemas)
            self.assertTrue((schemas / "example.org/widget_v1.json").is_file())
            self.assertFalse((schemas / "example.org/widget_v1beta1.json").exists())
            for version in ("v1", "v1beta1", "v2"):
                obj = {"kind": "Widget", "apiVersion": f"example.org/{version}", "metadata": {"name": "test"}}
                errors = check([("app", obj)], scopes, {"app": "test"}, {"test"})
                if version == "v1":
                    self.assertEqual(errors, [])
                else:
                    self.assertIn("no served API", errors[0])

    def test_cronjob_required_references_across_applications(self):
        job, item = yaml.safe_load_all("""
apiVersion: batch/v1
kind: CronJob
metadata: {name: sample}
spec:
  jobTemplate:
    spec:
      template:
        spec:
          serviceAccountName: jobs
          initContainers:
            - envFrom: [{secretRef: {name: external}}]
          containers:
            - env: [{valueFrom: {configMapKeyRef: {name: config, key: missing}}}]
          volumes:
            - persistentVolumeClaim: {claimName: task-data}
            - projected:
                sources:
                  - secret: {name: credentials}
                  - configMap: {name: optional, optional: true}
---
apiVersion: onepassword.com/v1
kind: OnePasswordItem
metadata: {name: external}
""")
        config = {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "config"}, "data": {}}
        resources = [("app", job), ("operator", item), ("app", config)]
        scopes = {(obj["apiVersion"], obj["kind"]): True for _, obj in resources}
        destinations = {"app": "test", "operator": "test"}
        errors = check(resources, scopes, destinations, {"test"})
        self.assertEqual(len(errors), 4)
        for required in ("ServiceAccount/jobs", "ConfigMap/config key missing", "PersistentVolumeClaim/task-data",
                         "Secret/credentials"):
            self.assertIn(required, "\n".join(errors))
        item["metadata"]["namespace"] = "other"
        errors = check(resources, scopes, destinations, {"test"})
        self.assertIn("Namespace/other", "\n".join(errors))
        self.assertIn("Secret/external", "\n".join(errors))
        self.assertEqual(len(errors), 6)

    def test_two_apps_cannot_own_the_same_namespace(self):
        ns = {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": "shared"}}
        errors = check([("main", ns), ("restore", ns)], {("v1", "Namespace"): False}, {}, set())
        self.assertIn("also managed by main", errors[0])

    def test_volsync_watches_snapshots_even_without_snapshot_resources(self):
        manager = {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": "volsync"}}
        scopes = {("apps/v1", "Deployment"): True, ("snapshot.storage.k8s.io/v1", "VolumeSnapshotClass"): False}
        objects = [("volsync", manager)]
        errors = check(objects, scopes, {"volsync": "volsync-system"}, {"volsync-system"})
        self.assertEqual(len(errors), 1)
        self.assertIn("snapshot.storage.k8s.io/v1 VolumeSnapshot API", errors[0])
        scopes["snapshot.storage.k8s.io/v1", "VolumeSnapshot"] = True
        self.assertEqual(check(objects, scopes, {"volsync": "volsync-system"}, {"volsync-system"}), [])

    def test_cnpg_reader_and_writer_have_independent_dependencies(self):
        cluster = yaml.safe_load("""
apiVersion: postgresql.cnpg.io/v1
kind: Cluster
metadata: {name: database}
spec:
  storage: {size: 1Gi}
  imageCatalogRef: {kind: ImageCatalog, name: images}
  superuserSecret: {name: admin}
  managed:
    roles:
      - name: user
        passwordSecret: {name: login}
  plugins:
    - name: barman-cloud.cloudnative-pg.io
      parameters: {barmanObjectName: writer}
  externalClusters:
    - name: backup
      plugin:
        name: barman-cloud.cloudnative-pg.io
        parameters: {barmanObjectName: reader}
""")
        errors = check([("db", cluster)], {("postgresql.cnpg.io/v1", "Cluster"): True}, {"db": "db"}, {"db"})
        self.assertEqual(len(errors), 5)
        for ref in ("Secret/admin", "Secret/login", "ImageCatalog/images", "ObjectStore/reader", "ObjectStore/writer"):
            self.assertIn(f"db/{ref}", "\n".join(errors))

    def test_backup_credentials_and_restore_claim_are_required(self):
        objects = yaml.safe_load_all("""
apiVersion: barmancloud.cnpg.io/v1
kind: ObjectStore
metadata: {name: store}
spec:
  configuration:
    s3Credentials:
      accessKeyId: {name: barman, key: id}
---
apiVersion: volsync.backube/v1alpha1
kind: ReplicationDestination
metadata: {name: restore}
spec:
  restic:
    destinationPVC: restored
    repository: repo
    customCA: {configMapName: trust, key: ca.pem}
""")
        resources = [("app", obj) for obj in objects]
        scopes = {(obj["apiVersion"], obj["kind"]): True for _, obj in resources}
        errors = check(resources, scopes, {"app": "db"}, {"db"})
        self.assertEqual(len(errors), 4)
        for missing in ("Secret/barman key id", "PersistentVolumeClaim/restored", "Secret/repo",
                        "ConfigMap/trust key ca.pem"):
            self.assertIn(missing, "\n".join(errors))

    def test_known_gap_is_limited_to_one_consumer_and_key(self):
        app = "fuzzy-octo-doodle"
        backend = yaml.safe_load("""
apiVersion: apps/v1
kind: Deployment
metadata: {name: backend}
spec:
  template:
    spec:
      containers:
        - env:
            - valueFrom:
                secretKeyRef: {name: fuzzy-octo-doodle-auth, key: BETTER_AUTH_SECRET}
            - valueFrom:
                secretKeyRef: {name: fuzzy-octo-doodle-auth, key: OTHER}
""")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            errors = check([(app, backend)], {("apps/v1", "Deployment"): True}, {app: app}, {app})
        self.assertIn("::warning::", output.getvalue())
        self.assertIn("BETTER_AUTH_SECRET", output.getvalue())
        self.assertEqual(len(errors), 1)
        self.assertIn("key OTHER", errors[0])
        backend["metadata"]["name"] = "frontend"
        errors = check([(app, backend)], {("apps/v1", "Deployment"): True}, {app: app}, {app})
        self.assertEqual(len(errors), 2)
