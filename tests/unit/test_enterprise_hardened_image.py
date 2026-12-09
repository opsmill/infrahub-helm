"""Render tests for the hardened image check of the infrahub-enterprise chart.

They run `helm template` on a copy of the chart without its dependencies: the check reads only the
values, so the tests need the `helm` binary but no network and no vcluster.
"""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHART_DIR = Path(__file__).resolve().parents[2] / "charts" / "infrahub-enterprise"
APP_VERSION = yaml.safe_load((CHART_DIR / "Chart.yaml").read_text())["appVersion"]
FLAVOR = "infrahub.global.infrahubImageFlavor"
PREFECT_TAG = "infrahub.prefect-server.global.prefect.image.prefectTag"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")


@pytest.fixture(scope="module")
def chart(tmp_path_factory) -> Path:
    """A copy of the chart without its dependencies."""
    target = tmp_path_factory.mktemp("chart") / "infrahub-enterprise"
    shutil.copytree(CHART_DIR, target, ignore=shutil.ignore_patterns("charts", "Chart.lock"))
    chart_yaml = yaml.safe_load((target / "Chart.yaml").read_text())
    chart_yaml.pop("dependencies")
    (target / "Chart.yaml").write_text(yaml.safe_dump(chart_yaml))
    return target


def helm_template(chart: Path, *sets: str) -> subprocess.CompletedProcess:
    cmd = ["helm", "template", "t", str(chart)]
    for item in sets:
        cmd.extend(["--set", item])
    return subprocess.run(cmd, check=False, capture_output=True, text=True)


@pytest.mark.parametrize(
    "sets",
    [
        pytest.param([], id="no-flavor"),
        pytest.param([f"{FLAVOR}=avd"], id="avd"),
        pytest.param([f"{FLAVOR}=hardened", f"{PREFECT_TAG}={APP_VERSION}-hardened"], id="hardened"),
        pytest.param(
            [f"{FLAVOR}=hardened", "infrahub.global.infrahubTag=1.12.4", f"{PREFECT_TAG}=1.12.4-hardened"],
            id="hardened-pinned-version",
        ),
        pytest.param([f"{FLAVOR}=avd-hardened", f"{PREFECT_TAG}={APP_VERSION}-hardened"], id="avd-hardened"),
        pytest.param(
            [f"{FLAVOR}=avd-hardened", f"{PREFECT_TAG}={APP_VERSION}-avd-hardened"], id="avd-hardened-same-flavor"
        ),
        pytest.param([f"{FLAVOR}=hardened", "infrahub.prefect-server.enabled=false"], id="hardened-external-prefect"),
    ],
)
def test_renders(chart: Path, sets: list[str]) -> None:
    result = helm_template(chart, *sets)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("sets", "expected", "current"),
    [
        pytest.param([f"{FLAVOR}=hardened"], f"{APP_VERSION}-hardened", "not set", id="prefect-tag-not-set"),
        pytest.param(
            [f"{FLAVOR}=hardened", f"{PREFECT_TAG}={APP_VERSION}"],
            f"{APP_VERSION}-hardened",
            f'"{APP_VERSION}"',
            id="prefect-tag-debian",
        ),
        pytest.param(
            [f"{FLAVOR}=hardened", f"{PREFECT_TAG}=1.12.4-hardened"],
            f"{APP_VERSION}-hardened",
            '"1.12.4-hardened"',
            id="prefect-tag-other-version",
        ),
        pytest.param(
            [f"{FLAVOR}=hardened", "infrahub.global.infrahubTag=1.12.4", f"{PREFECT_TAG}={APP_VERSION}-hardened"],
            "1.12.4-hardened",
            f'"{APP_VERSION}-hardened"',
            id="pinned-version-prefect-tag-chart-version",
        ),
        pytest.param(
            [f"{FLAVOR}=avd-hardened", f"{PREFECT_TAG}={APP_VERSION}"],
            f"{APP_VERSION}-hardened",
            f'"{APP_VERSION}"',
            id="avd-hardened-prefect-tag-debian",
        ),
    ],
)
def test_fails_when_prefect_server_keeps_another_image(
    chart: Path, sets: list[str], expected: str, current: str
) -> None:
    result = helm_template(chart, *sets)
    assert result.returncode != 0
    assert f'set {PREFECT_TAG} to "{expected}" (it is {current}' in result.stderr
