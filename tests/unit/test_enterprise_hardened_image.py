"""Render tests for the hardened image check of the infrahub-enterprise chart.

They run `helm template` on a copy of the chart with its `infrahub` dependency, so the check sees the
default `prefectTag` of that chart. They need the `helm` binary and the network once, to download the
dependency. They need no vcluster.
"""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHART_DIR = Path(__file__).resolve().parents[2] / "charts" / "infrahub-enterprise"
APP_VERSION = yaml.safe_load((CHART_DIR / "Chart.yaml").read_text())["appVersion"]
FLAVOR = "infrahub.global.infrahubImageFlavor"
INFRAHUB_TAG = "infrahub.global.infrahubTag"
PREFECT_TAG = "infrahub.prefect-server.global.prefect.image.prefectTag"
DIGEST = "sha256:" + "0" * 64

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")


@pytest.fixture(scope="module")
def chart(tmp_path_factory) -> Path:
    """A copy of the chart with its dependencies downloaded from their repositories."""
    target = tmp_path_factory.mktemp("chart") / "infrahub-enterprise"
    shutil.copytree(CHART_DIR, target, ignore=shutil.ignore_patterns("charts", "Chart.lock"))
    built = subprocess.run(["helm", "dependency", "build", str(target)], check=False, capture_output=True, text=True)
    assert built.returncode == 0, built.stderr
    return target


def helm_template(chart: Path, *sets: str) -> subprocess.CompletedProcess:
    cmd = ["helm", "template", "t", str(chart)]
    for item in sets:
        cmd.extend(["--set", item])
    return subprocess.run(cmd, check=False, capture_output=True, text=True)


def prefect_server_image(stdout: str) -> str:
    docs = [doc for doc in yaml.safe_load_all(stdout) if doc]
    deployment = next(d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "prefect-server")
    return deployment["spec"]["template"]["spec"]["containers"][0]["image"]


@pytest.mark.parametrize(
    ("sets", "prefect_tag"),
    [
        pytest.param([], APP_VERSION, id="no-flavor"),
        pytest.param([f"{FLAVOR}=avd"], APP_VERSION, id="avd"),
        pytest.param(
            [f"{FLAVOR}=hardened", f"{PREFECT_TAG}={APP_VERSION}-hardened"], f"{APP_VERSION}-hardened", id="hardened"
        ),
        pytest.param(
            [f"{FLAVOR}=hardened", f"{INFRAHUB_TAG}=1.12.4", f"{PREFECT_TAG}=1.12.4-hardened"],
            "1.12.4-hardened",
            id="hardened-pinned-version",
        ),
        pytest.param(
            [f"{FLAVOR}=hardened", f"{PREFECT_TAG}={APP_VERSION}-hardened@{DIGEST}"],
            f"{APP_VERSION}-hardened@{DIGEST}",
            id="hardened-digest",
        ),
        pytest.param(
            [f"{INFRAHUB_TAG}={APP_VERSION}-hardened", f"{PREFECT_TAG}={APP_VERSION}-hardened"],
            f"{APP_VERSION}-hardened",
            id="hardened-through-infrahub-tag",
        ),
        pytest.param(
            [f"{FLAVOR}=avd-hardened", f"{PREFECT_TAG}={APP_VERSION}-hardened"],
            f"{APP_VERSION}-hardened",
            id="avd-hardened",
        ),
        pytest.param(
            [f"{FLAVOR}=avd-hardened", f"{PREFECT_TAG}={APP_VERSION}-avd-hardened"],
            f"{APP_VERSION}-avd-hardened",
            id="avd-hardened-same-flavor",
        ),
    ],
)
def test_renders(chart: Path, sets: list[str], prefect_tag: str) -> None:
    result = helm_template(chart, *sets)
    assert result.returncode == 0, result.stderr
    assert prefect_server_image(result.stdout).endswith(f":{prefect_tag}")


def test_renders_with_external_prefect_server(chart: Path) -> None:
    result = helm_template(chart, f"{FLAVOR}=hardened", "infrahub.prefect-server.enabled=false")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("sets", "server_tag", "expected"),
    [
        pytest.param([f"{FLAVOR}=hardened"], f"{APP_VERSION}-hardened", f"{APP_VERSION}-hardened", id="default-tag"),
        pytest.param(
            [f"{FLAVOR}=hardened", f"{PREFECT_TAG}=1.12.4-hardened"],
            f"{APP_VERSION}-hardened",
            f"{APP_VERSION}-hardened",
            id="other-version",
        ),
        pytest.param(
            [f"{FLAVOR}=hardened", f"{INFRAHUB_TAG}=1.12.4", f"{PREFECT_TAG}={APP_VERSION}-hardened"],
            "1.12.4-hardened",
            "1.12.4-hardened",
            id="pinned-version-chart-prefect-tag",
        ),
        pytest.param(
            [f"{INFRAHUB_TAG}={APP_VERSION}-hardened"],
            f"{APP_VERSION}-hardened",
            f"{APP_VERSION}-hardened",
            id="hardened-through-infrahub-tag-default-tag",
        ),
        pytest.param(
            [f"{FLAVOR}=avd-hardened", f"{PREFECT_TAG}={APP_VERSION}"],
            f"{APP_VERSION}-avd-hardened",
            f"{APP_VERSION}-hardened",
            id="avd-hardened-debian-tag",
        ),
    ],
)
def test_fails_when_prefect_server_keeps_another_image(
    chart: Path, sets: list[str], server_tag: str, expected: str
) -> None:
    result = helm_template(chart, *sets)
    assert result.returncode != 0
    assert f'the Infrahub server runs the hardened image tag "{server_tag}"' in result.stderr
    assert f'set {PREFECT_TAG} to "{expected}"' in result.stderr
