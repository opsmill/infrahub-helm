"""Render tests for the update strategy and the readiness probe of the task worker.

They run `helm template` on copies of the `infrahub` and `infrahub-enterprise` charts without their
dependencies, with Neo4j, Valkey, RabbitMQ and the Prefect server turned off, because only the task
worker Deployment is checked. They need the `helm` binary and no network.
"""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHARTS_DIR = Path(__file__).resolve().parents[2] / "charts"
VALUES = yaml.safe_load((CHARTS_DIR / "infrahub" / "values.yaml").read_text())
DEFAULT_PROBE = VALUES["infrahubTaskWorker"]["infrahubTaskWorker"]["readinessProbe"]
DEFAULT_STRATEGY = VALUES["infrahubTaskWorker"]["strategy"]
DEFAULT_ARGS = VALUES["infrahubTaskWorker"]["infrahubTaskWorker"]["args"]
HEALTHCHECK_FLAG = "--with-healthcheck"
SUBCHARTS = ("neo4j", "valkey", "rabbitmq", "prefect-server")
TASK_WORKER_CONTAINER = "infrahub-task-worker"
ENTERPRISE_VALUES_FILES = [
    None,
    "values.small.yaml",
    "values.medium.yaml",
    "values.medium-data.yaml",
    "values.large.yaml",
    "values.large-data.yaml",
    "values.openshift.yaml",
]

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


def render_task_worker(chart: Path, values: dict, values_file: Path | None = None, prefix: str = "") -> dict:
    """Render the chart and return its task worker Deployment."""
    sets = [arg for name in SUBCHARTS for arg in ("--set", f"{prefix}{name}.enabled=false")]
    files = ["--values", str(values_file)] if values_file else []
    result = subprocess.run(
        ["helm", "template", "rollout-test", str(chart), *sets, *files, "--values", "-"],
        input=yaml.safe_dump(values),
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr

    deployments = [
        resource
        for resource in yaml.safe_load_all(result.stdout)
        if resource
        and resource["kind"] == "Deployment"
        and resource["spec"]["template"]["spec"]["containers"][0]["name"] == TASK_WORKER_CONTAINER
    ]
    assert len(deployments) == 1
    return deployments[0]


def readiness_probe(deployment: dict) -> dict | None:
    return deployment["spec"]["template"]["spec"]["containers"][0].get("readinessProbe")


def test_task_worker_keeps_running_pods_until_new_ones_are_ready_by_default(charts: dict[str, Path]) -> None:
    deployment = render_task_worker(charts["infrahub"], {})

    assert deployment["spec"]["strategy"] == DEFAULT_STRATEGY
    assert DEFAULT_STRATEGY["rollingUpdate"]["maxUnavailable"] == 0
    assert readiness_probe(deployment) == DEFAULT_PROBE
    assert DEFAULT_PROBE["httpGet"] == {"path": "/health", "port": 8080}
    assert HEALTHCHECK_FLAG in DEFAULT_ARGS


def test_readiness_probe_keeps_the_settings_of_the_values(charts: dict[str, Path]) -> None:
    values = {
        "infrahubTaskWorker": {
            "infrahubTaskWorker": {"readinessProbe": {"httpGet": {"port": 9090}, "failureThreshold": 10}}
        }
    }

    deployment = render_task_worker(charts["infrahub"], values)

    assert readiness_probe(deployment) == {
        **DEFAULT_PROBE,
        "httpGet": {"path": "/health", "port": 9090},
        "failureThreshold": 10,
    }


def test_readiness_probe_with_another_check_drops_the_default_check(charts: dict[str, Path]) -> None:
    check = {"port": 8080}
    values = {"infrahubTaskWorker": {"infrahubTaskWorker": {"readinessProbe": {"httpGet": None, "tcpSocket": check}}}}

    deployment = render_task_worker(charts["infrahub"], values)

    probe = readiness_probe(deployment)
    assert probe["tcpSocket"] == check
    assert "httpGet" not in probe


def test_readiness_probe_set_to_null_is_removed(charts: dict[str, Path]) -> None:
    values = {"infrahubTaskWorker": {"infrahubTaskWorker": {"readinessProbe": None}}}

    deployment = render_task_worker(charts["infrahub"], values)

    assert readiness_probe(deployment) is None


def test_readiness_probe_needs_the_healthcheck_argument(charts: dict[str, Path]) -> None:
    args = [arg for arg in DEFAULT_ARGS if arg != HEALTHCHECK_FLAG]
    values = {"infrahubTaskWorker": {"infrahubTaskWorker": {"args": args}}}

    deployment = render_task_worker(charts["infrahub"], values)

    assert readiness_probe(deployment) is None


def test_recreate_strategy_without_rolling_update_settings(charts: dict[str, Path]) -> None:
    values = {"infrahubTaskWorker": {"strategy": {"type": "Recreate", "rollingUpdate": None}}}

    deployment = render_task_worker(charts["infrahub"], values)

    assert deployment["spec"]["strategy"] == {"type": "Recreate"}


@pytest.mark.parametrize("values_file", ENTERPRISE_VALUES_FILES, ids=lambda name: name or "values.yaml")
def test_enterprise_task_workers_keep_running_pods_until_new_ones_are_ready(
    charts: dict[str, Path], values_file: str | None
) -> None:
    chart = charts["infrahub-enterprise"]
    # The license value lets the render pass on chart versions that require it; earlier versions ignore it.
    values = {"infrahub": {"licenseAgreement": "eval"}}

    deployment = render_task_worker(
        chart, values, values_file=chart / values_file if values_file else None, prefix="infrahub."
    )

    assert deployment["spec"]["strategy"] == DEFAULT_STRATEGY
    assert readiness_probe(deployment) == DEFAULT_PROBE
