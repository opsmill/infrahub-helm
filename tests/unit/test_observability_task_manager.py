"""Render tests for the address of the task manager in the infrahub-observability chart.

They run `helm template` on a copy of the chart without its dependencies. They need the `helm`
binary, and no network and no vcluster.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHART_DIR = Path(__file__).resolve().parents[2] / "charts" / "infrahub-observability"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")


@pytest.fixture(scope="module")
def chart(tmp_path_factory) -> Path:
    target = tmp_path_factory.mktemp("chart") / "infrahub-observability"
    shutil.copytree(CHART_DIR, target, ignore=shutil.ignore_patterns("charts", "Chart.lock"))
    chart_yaml = yaml.safe_load((target / "Chart.yaml").read_text())
    del chart_yaml["dependencies"]
    (target / "Chart.yaml").write_text(yaml.safe_dump(chart_yaml))
    return target


def render(chart: Path, *args: str) -> list[dict]:
    result = subprocess.run(["helm", "template", "obs", str(chart), *args], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return [doc for doc in yaml.safe_load_all(result.stdout) if doc]


def exporter_url(docs: list[dict]) -> str:
    urls = [
        variable["value"]
        for doc in docs
        if doc["kind"] == "Deployment"
        for container in doc["spec"]["template"]["spec"]["containers"]
        for variable in container.get("env") or []
        if variable["name"] == "PREFECT_API_URL"
    ]
    assert len(urls) == 1
    return urls[0]


def scrape_target(docs: list[dict]) -> str:
    """The scheme and the address that Alloy scrapes the metrics of the task manager from."""
    configs = [text for doc in docs if doc["kind"] == "ConfigMap" for text in doc["data"].values()]
    blocks = [match for text in configs for match in re.findall(r'prometheus\.scrape "prefect" \{.*?\n\s*\}\n', text, re.S)]
    assert len(blocks) == 1
    address = re.search(r'"__address__" = "([^"]+)"', blocks[0])
    scheme = re.search(r'scheme\s+= "([^"]+)"', blocks[0])
    assert address and scheme
    return f"{scheme.group(1)}://{address.group(1)}"


def test_the_task_manager_of_the_infrahub_chart_is_the_default(chart):
    infrahub_values = yaml.safe_load((CHART_DIR.parent / "infrahub" / "values.yaml").read_text())
    service = infrahub_values["prefect-server"]["fullnameOverride"]

    docs = render(chart)

    assert exporter_url(docs) == f"http://{service}:4200/api"
    assert scrape_target(docs) == f"http://{service}:4200"


@pytest.mark.parametrize("address", ["http://prefect-server:4200", "https://tasks.example.com"])
def test_a_configured_url_applies_to_the_exporter_and_to_the_metrics(chart, address):
    docs = render(chart, "--set", f"prefectExporter.prefectApiUrl={address}/api")

    assert exporter_url(docs) == f"{address}/api"
    assert scrape_target(docs) == address
