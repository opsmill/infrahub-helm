"""Tests of scripts/bump_chart.py on a copy of the infrahub-sync chart."""

import importlib.util
import shutil
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def bump_chart(tmp_path, monkeypatch):
    """Return the script as a module that works on a copy of the chart, at appVersion 3.0.0."""
    spec = importlib.util.spec_from_file_location("bump_chart", ROOT / "scripts" / "bump_chart.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source = ROOT / "charts" / "infrahub-sync"
    copy = tmp_path / "infrahub-sync"
    copy.mkdir()
    app_version = yaml.safe_load((source / "Chart.yaml").read_text())["appVersion"]
    for name in ("Chart.yaml", "values.yaml", "README.md"):
        shutil.copy(source / name, copy / name)
        # The script refuses to move `appVersion` from a pre-release.
        text = (copy / name).read_text().replace(app_version, "3.0.0")
        (copy / name).write_text(text)
    monkeypatch.setattr(module, "CHARTS", tmp_path)
    return module


def test_app_version_moves_the_prefect_server_image_too(bump_chart):
    """The chart refuses to render when the Prefect server runs another image than Sync."""
    bump_chart.app_version("infrahub-sync", "3.1.0", None)
    chart = bump_chart.CHARTS / "infrahub-sync"
    assert yaml.safe_load((chart / "Chart.yaml").read_text())["appVersion"] == "3.1.0"
    values = yaml.safe_load((chart / "values.yaml").read_text())
    assert values["prefect-server"]["global"]["prefect"]["image"]["prefectTag"] == "3.1.0"
    [row] = [
        line for line in (chart / "README.md").read_text().splitlines() if ".prefectTag |" in line
    ]
    assert '| `"3.1.0"` |' in row


def test_app_version_leaves_a_prefect_tag_of_another_image(bump_chart):
    """The `infrahub` chart sets `prefectTag` to an Infrahub version, not to its own release."""
    chart = bump_chart.CHARTS / "infrahub-sync"
    text = (chart / "values.yaml").read_text().replace("prefectTag: 3.0.0", "prefectTag: 1.2.3")
    (chart / "values.yaml").write_text(text)
    bump_chart.app_version("infrahub-sync", "3.0.1", None)
    values = yaml.safe_load((chart / "values.yaml").read_text())
    assert values["prefect-server"]["global"]["prefect"]["image"]["prefectTag"] == "1.2.3"
