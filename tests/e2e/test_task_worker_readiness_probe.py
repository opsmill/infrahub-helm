"""Task worker readiness probe checks that render the local charts without a Kubernetes cluster."""

import subprocess
from pathlib import Path

import pytest
import yaml

TASK_WORKER_CONTAINER = "infrahub-task-worker"
DEFAULT_PROBE = {
    "httpGet": {"path": "/health", "port": 8080, "scheme": "HTTP"},
    "initialDelaySeconds": 10,
    "periodSeconds": 5,
    "timeoutSeconds": 5,
    "failureThreshold": 3,
}
ARGS_WITHOUT_HEALTHCHECK = [
    "prefect",
    "worker",
    "start",
    "--type",
    "infrahubasync",
    "--pool",
    "infrahub-worker",
]


def _render(chart: Path, values: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["helm", "template", "probe-test", str(chart), "--values", "-"],
        input=values,
        text=True,
        capture_output=True,
        check=False,
    )


def _task_worker_probe(result: subprocess.CompletedProcess[str]) -> dict | None:
    assert result.returncode == 0, result.stderr

    containers = [
        container
        for resource in yaml.safe_load_all(result.stdout)
        if resource and resource["kind"] == "Deployment"
        for container in resource["spec"]["template"]["spec"]["containers"]
        if container["name"] == TASK_WORKER_CONTAINER
    ]
    assert len(containers) == 1
    return containers[0].get("readinessProbe")


@pytest.mark.infrahub
def test_task_worker_has_the_readiness_probe_by_default(staged_charts: dict[str, Path]) -> None:
    result = _render(staged_charts["infrahub"], "{}\n")

    assert _task_worker_probe(result) == DEFAULT_PROBE


@pytest.mark.infrahub
def test_readiness_probe_keeps_the_settings_of_the_values(staged_charts: dict[str, Path]) -> None:
    values = {
        "infrahubTaskWorker": {
            "infrahubTaskWorker": {
                "readinessProbe": {"httpGet": {"port": 9090}, "failureThreshold": 10}
            }
        }
    }

    result = _render(staged_charts["infrahub"], yaml.safe_dump(values))

    expected = {
        **DEFAULT_PROBE,
        "httpGet": {**DEFAULT_PROBE["httpGet"], "port": 9090},
        "failureThreshold": 10,
    }
    assert _task_worker_probe(result) == expected


@pytest.mark.infrahub
def test_readiness_probe_set_to_null_is_removed(staged_charts: dict[str, Path]) -> None:
    values = "infrahubTaskWorker:\n  infrahubTaskWorker:\n    readinessProbe: null\n"

    result = _render(staged_charts["infrahub"], values)

    assert _task_worker_probe(result) is None


@pytest.mark.infrahub
def test_readiness_probe_needs_the_healthcheck_argument(staged_charts: dict[str, Path]) -> None:
    values = {"infrahubTaskWorker": {"infrahubTaskWorker": {"args": ARGS_WITHOUT_HEALTHCHECK}}}

    result = _render(staged_charts["infrahub"], yaml.safe_dump(values))

    assert _task_worker_probe(result) is None


@pytest.mark.enterprise
def test_enterprise_task_worker_has_the_readiness_probe(staged_charts: dict[str, Path]) -> None:
    # The license values let the render pass on chart versions that require them; older versions ignore them.
    values = {
        "infrahub": {
            "licenseAgreement": "eval",
            "neo4j": {"neo4j": {"acceptLicenseAgreement": "eval"}},
        }
    }

    result = _render(staged_charts["infrahub-enterprise"], yaml.safe_dump(values))

    assert _task_worker_probe(result) == DEFAULT_PROBE
