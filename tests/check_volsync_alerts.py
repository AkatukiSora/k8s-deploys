import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml


def main():
    repository_root = Path(__file__).resolve().parents[1]
    rule_resource = yaml.safe_load(
        (repository_root / "apps/kube-prometheus-stack/volsync-prometheus-rules.yaml").read_text(encoding="utf-8")
    )
    fixture = repository_root / "tests/fixtures/volsync/alerts.test.yaml"

    with tempfile.TemporaryDirectory(prefix="volsync-promtool-") as directory:
        temporary_directory = Path(directory)
        rules = temporary_directory / "rules.yaml"
        rules.write_text(yaml.safe_dump(rule_resource["spec"], sort_keys=False), encoding="utf-8")
        shutil.copyfile(fixture, temporary_directory / "alerts.test.yaml")
        subprocess.run(["promtool", "check", "rules", str(rules)], check=True)
        subprocess.run(["promtool", "test", "rules", str(temporary_directory / "alerts.test.yaml")], check=True)


if __name__ == "__main__":
    main()
