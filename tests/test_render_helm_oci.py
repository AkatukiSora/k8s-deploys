import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / ".github" / "scripts"))

import render  # noqa: E402


HELM_MANIFEST = """apiVersion: v1
kind: ConfigMap
metadata:
  name: helm-rendered
"""


class RenderHelmOciTests(unittest.TestCase):
    def test_argo_oci_source_renders_with_resolved_values_and_local_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "repo"
            (root / "installs").mkdir(parents=True)
            values = root / "apps" / "fixture" / "values.yaml"
            values.parent.mkdir(parents=True)
            values.write_text("fromFile: true\n", encoding="utf-8")
            resources = root / "apps" / "fixture" / "resources"
            resources.mkdir()
            (resources / "configmap.yaml").write_text(
                "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: local-rendered\n",
                encoding="utf-8",
            )
            (root / "installs" / "fixture.yaml").write_text(
                """apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: fixture
spec:
  destination:
    namespace: fixture-ns
  sources:
    - repoURL: registry.example.test/charts
      chart: fixture-chart
      targetRevision: 1.2.3
      helm:
        releaseName: fixture-release
        valueFiles:
          - $repo/apps/fixture/values.yaml
        valuesObject:
          fromObject: true
    - repoURL: https://github.com/AkatukiSora/k8s-deploys.git
      ref: repo
      targetRevision: HEAD
      path: apps/fixture/resources
""",
                encoding="utf-8",
            )
            commands = []
            rendered_values = []

            def fake_run(command, **kwargs):
                commands.append(command)
                rendered_values.extend(
                    Path(command[index + 1]).read_text(encoding="utf-8")
                    for index, argument in enumerate(command[:-1])
                    if argument == "--values"
                )
                return subprocess.CompletedProcess(command, 0, HELM_MANIFEST, "")

            output = root / "rendered"
            with patch.object(render.subprocess, "run", side_effect=fake_run):
                self.assertEqual(render.render(root, output), 0)

            self.assertEqual(len(commands), 1)
            command = commands[0]
            self.assertEqual(command[:4], [
                "helm", "template", "fixture-release",
                "oci://registry.example.test/charts/fixture-chart",
            ])
            self.assertIn("--namespace", command)
            self.assertIn("fixture-ns", command)
            self.assertIn(f"--version=1.2.3", command)
            self.assertNotIn("--repo", command)
            self.assertIn(str(values), command)
            self.assertEqual(command.count("--values"), 2)
            self.assertEqual(rendered_values, ["fromFile: true\n", "fromObject: true\n"])

            rendered = (output / "fixture.yaml").read_text(encoding="utf-8")
            self.assertIn("name: helm-rendered", rendered)
            self.assertIn("name: local-rendered", rendered)

    def test_existing_oci_http_and_unsupported_repositories_keep_their_arguments(self):
        cases = [
            (
                "oci://registry.example.test/charts/",
                "widget",
                ["--version", "1.2.3"],
            ),
            (
                "https://charts.example.test/stable",
                "widget",
                ["--repo", "https://charts.example.test/stable", "--version", "1.2.3"],
            ),
            (
                "file:///srv/charts",
                "widget",
                ["--repo", "file:///srv/charts", "--version", "1.2.3"],
            ),
        ]
        for repo_url, chart, expected_arguments in cases:
            with self.subTest(repo_url=repo_url), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                commands = []

                def fake_run(command, **kwargs):
                    commands.append(command)
                    return subprocess.CompletedProcess(command, 0, HELM_MANIFEST, "")

                app = {
                    "metadata": {"name": "fixture"},
                    "spec": {
                        "destination": {},
                        "source": {
                            "repoURL": repo_url,
                            "chart": chart,
                            "targetRevision": "1.2.3",
                        },
                    },
                }
                with patch.object(render.subprocess, "run", side_effect=fake_run):
                    rendered = render.render_application(app, root, root / "work")

                self.assertEqual(rendered, HELM_MANIFEST)
                self.assertEqual(len(commands), 1)
                self.assertEqual(commands[0][3], f"{repo_url.rstrip('/')}/{chart}" if repo_url.startswith("oci://") else chart)
                self.assertIn("--kube-version", commands[0])
                self.assertEqual(commands[0][commands[0].index("--api-versions") + 1], "networking.k8s.io/v1/Ingress")
                self.assertEqual(commands[0][-len(expected_arguments):], expected_arguments)

    def test_native_oci_chart_digest_uses_digest_reference_without_version_flag(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            values = root / "apps" / "fixture" / "values.yaml"
            values.parent.mkdir(parents=True)
            values.write_text("fromFile: true\n", encoding="utf-8")
            resources = root / "apps" / "fixture" / "resources"
            resources.mkdir()
            (resources / "configmap.yaml").write_text(
                "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: local-rendered\n",
                encoding="utf-8",
            )
            digest = "sha256:" + "a" * 64
            chart_url = "oci://registry.example.test/charts/fixture-chart"
            app = {
                "metadata": {"name": "fixture"},
                "spec": {
                    "destination": {"namespace": "fixture-ns"},
                    "sources": [
                        {
                            "repoURL": chart_url,
                            "path": ".",
                            "targetRevision": digest,
                            "helm": {
                                "releaseName": "fixture-release",
                                "valueFiles": ["$repo/apps/fixture/values.yaml"],
                            },
                        },
                        {
                            "repoURL": "https://github.com/AkatukiSora/k8s-deploys.git",
                            "targetRevision": "master",
                            "ref": "repo",
                            "path": "apps/fixture/resources",
                        },
                    ],
                },
            }
            commands = []

            def fake_run(command, **kwargs):
                commands.append(command)
                return subprocess.CompletedProcess(command, 0, HELM_MANIFEST, "")

            with patch.object(render.subprocess, "run", side_effect=fake_run):
                rendered = render.render_application(app, root, root / "work")

            self.assertEqual(len(commands), 1)
            self.assertEqual(commands[0][:4], [
                "helm",
                "template",
                "fixture-release",
                f"{chart_url}@{digest}",
            ])
            self.assertNotIn("--version", commands[0])
            self.assertIn(str(values), commands[0])
            self.assertIn("name: helm-rendered", rendered)
            self.assertIn("name: local-rendered", rendered)

    def test_failed_commands_redact_token_bearing_urls(self):
        token_urls = (
            "https://registry.example.test/charts?token=fixture-secret",
            "registry.example.test?token=fixture-host-secret",
        )

        def failed_run(command, **kwargs):
            return subprocess.CompletedProcess(command, 1, "", f"failed to fetch {' '.join(token_urls)}")

        with patch.object(render.subprocess, "run", side_effect=failed_run):
            with self.assertRaises(RuntimeError) as error:
                render.run(["helm", "repo", "add", "private", *token_urls])

        for token_url in token_urls:
            self.assertNotIn(token_url, str(error.exception))
        self.assertNotIn("fixture-secret", str(error.exception))
        self.assertNotIn("fixture-host-secret", str(error.exception))


if __name__ == "__main__":
    unittest.main()
