"""Render tests for the check that refuses values of the cache under the `redis` key.

They run `helm template` on copies of the `infrahub` and `infrahub-enterprise` charts without their
dependencies. They need the `helm` binary and no network.
"""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHARTS_DIR = Path(__file__).resolve().parents[2] / "charts"
REFUSAL = "The values of the bundled cache are read under `valkey`, with the keys of the official Valkey chart"
SUBCHARTS_OFF = ("neo4j.enabled=false", "valkey.enabled=false", "prefect-server.enabled=false")

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")


def _copy_without_dependencies(source: Path, target: Path) -> Path:
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("charts", "Chart.lock"))
    chart_yaml = yaml.safe_load((target / "Chart.yaml").read_text())
    chart_yaml["dependencies"] = []
    (target / "Chart.yaml").write_text(yaml.safe_dump(chart_yaml))
    return target


@pytest.fixture(scope="module")
def charts(tmp_path_factory) -> dict[str, Path]:
    """Copies of the infrahub chart and of the infrahub-enterprise chart that holds it, without other dependencies."""
    root = tmp_path_factory.mktemp("charts")
    infrahub = _copy_without_dependencies(CHARTS_DIR / "infrahub", root / "infrahub")
    enterprise = _copy_without_dependencies(CHARTS_DIR / "infrahub-enterprise", root / "infrahub-enterprise")
    (enterprise / "charts").mkdir()
    shutil.copytree(infrahub, enterprise / "charts" / "infrahub")
    return {"infrahub": infrahub, "infrahub-enterprise": enterprise}


def helm_template(chart: Path, prefix: str, *sets: str) -> subprocess.CompletedProcess:
    args = [arg for item in (*SUBCHARTS_OFF, *sets) for arg in ("--set", f"{prefix}{item}")]
    if chart.name == "infrahub-enterprise":
        args.extend(["--set-string", "infrahub.licenseAgreement=eval"])
    return subprocess.run(
        ["helm", "template", "validation-test", str(chart), *args], capture_output=True, text=True, check=False
    )


@pytest.mark.parametrize(("chart_name", "prefix"), [("infrahub", ""), ("infrahub-enterprise", "infrahub.")])
@pytest.mark.parametrize("redis_value", ["redis.enabled=false", "redis.master.persistence.enabled=true"])
def test_values_under_the_redis_key_are_refused(charts, chart_name, prefix, redis_value):
    result = helm_template(charts[chart_name], prefix, redis_value)
    assert result.returncode != 0
    assert REFUSAL in result.stderr


@pytest.mark.parametrize(("chart_name", "prefix"), [("infrahub", ""), ("infrahub-enterprise", "infrahub.")])
def test_values_under_the_valkey_key_render(charts, chart_name, prefix):
    result = helm_template(charts[chart_name], prefix, "valkey.persistence.enabled=true")
    assert result.returncode == 0, result.stderr
