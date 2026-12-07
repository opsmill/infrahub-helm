"""License checks render the local charts without a Kubernetes cluster."""

import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.enterprise

LICENSE_ENV = "INFRAHUB_LICENSE_AGREEMENT"


def _render_enterprise(chart: Path, values: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "helm",
            "template",
            "license-test",
            str(chart),
            "--is-upgrade",
            "--set",
            "infrahub.neo4j.neo4j.acceptLicenseAgreement=eval",
            "--values",
            "-",
        ],
        input=values,
        text=True,
        capture_output=True,
        check=False,
    )


def _assert_license_environment(
    result: subprocess.CompletedProcess[str],
    license_value: str,
    upgrade_enabled: bool,
) -> None:
    assert result.returncode == 0, result.stderr

    environments = {}
    for resource in yaml.safe_load_all(result.stdout):
        if not resource or resource["kind"] not in ("Deployment", "Job"):
            continue
        for container in resource["spec"]["template"]["spec"]["containers"]:
            if container["name"] not in (
                "infrahub-server",
                "infrahub-task-worker",
                "infrahub-upgrade",
            ):
                continue
            workload = (resource["kind"], container["name"])
            assert workload not in environments
            environments[workload] = [
                entry
                for entry in container.get("env", [])
                if entry["name"] == LICENSE_ENV
            ]

    expected_entry = [{"name": LICENSE_ENV, "value": license_value}]
    expected = {
        ("Deployment", "infrahub-server"): expected_entry,
        ("Deployment", "infrahub-task-worker"): expected_entry,
    }
    if upgrade_enabled:
        expected[("Job", "infrahub-upgrade")] = expected_entry
    assert environments == expected


@pytest.mark.parametrize(
    ("raw_value", "problem"),
    [
        pytest.param(None, "is empty", id="omitted"),
        pytest.param("null", "is empty", id="null"),
        pytest.param('""', "is empty", id="empty"),
        pytest.param('"no"', "has a value that is not accepted", id="quoted-no"),
        pytest.param("no", "has a value that is not accepted", id="unquoted-no"),
        pytest.param("yes", "is a boolean", id="unquoted-yes"),
        pytest.param("true", "is a boolean", id="boolean"),
        pytest.param("42", "has a value that is not accepted", id="number"),
        pytest.param("[]", "has a value that is not accepted", id="list"),
        pytest.param("{}", "has a value that is not accepted", id="map"),
        pytest.param('"Eval"', "has a value that is not accepted", id="wrong-case"),
        pytest.param('"eval "', "has a value that is not accepted", id="whitespace"),
    ],
)
def test_invalid_license_agreement_stops_rendering(
    staged_charts: dict[str, Path], raw_value: str | None, problem: str
) -> None:
    values = "infrahub: {}\n"
    if raw_value is not None:
        values = f"infrahub:\n  licenseAgreement: {raw_value}\n"

    result = _render_enterprise(staged_charts["infrahub-enterprise"], values)

    assert result.returncode != 0
    assert f"infrahub.licenseAgreement {problem}" in result.stderr
    assert result.stdout == ""
    if problem == "is a boolean":
        assert 'quote it as "yes"' in result.stderr


@pytest.mark.parametrize("license_value", ["eval", "yes"])
@pytest.mark.parametrize("upgrade_enabled", [False, True])
def test_license_agreement_reaches_each_workload(
    staged_charts: dict[str, Path], license_value: str, upgrade_enabled: bool
) -> None:
    values = {
        "infrahub": {
            "licenseAgreement": license_value,
            "upgrade": {"enabled": upgrade_enabled},
        }
    }

    result = _render_enterprise(
        staged_charts["infrahub-enterprise"], yaml.safe_dump(values)
    )

    _assert_license_environment(result, license_value, upgrade_enabled)


@pytest.mark.parametrize("component", ["infrahubServer", "infrahubTaskWorker"])
@pytest.mark.parametrize("upgrade_enabled", [False, True])
@pytest.mark.parametrize(
    ("license_value", "env_value"),
    [("eval", "yes"), ("yes", "eval"), ("eval", ""), ("yes", "")],
)
def test_conflicting_license_environment_stops_rendering(
    staged_charts: dict[str, Path],
    component: str,
    upgrade_enabled: bool,
    license_value: str,
    env_value: str,
) -> None:
    values = {
        "infrahub": {
            "licenseAgreement": license_value,
            "upgrade": {"enabled": upgrade_enabled},
            component: {component: {"env": {LICENSE_ENV: env_value}}},
        }
    }

    result = _render_enterprise(
        staged_charts["infrahub-enterprise"], yaml.safe_dump(values)
    )

    assert result.returncode != 0
    assert (
        f"licenseAgreement and {component}.{component}.env.{LICENSE_ENV} "
        "set different values"
    ) in result.stderr
    assert result.stdout == ""


@pytest.mark.parametrize("license_value", ["eval", "yes"])
def test_matching_container_environment_does_not_duplicate_license_agreement(
    staged_charts: dict[str, Path], license_value: str
) -> None:
    values = {
        "infrahub": {
            "licenseAgreement": license_value,
            "upgrade": {"enabled": True},
            "infrahubServer": {"infrahubServer": {"env": {LICENSE_ENV: license_value}}},
            "infrahubTaskWorker": {
                "infrahubTaskWorker": {"env": {LICENSE_ENV: license_value}}
            },
        }
    }

    result = _render_enterprise(
        staged_charts["infrahub-enterprise"], yaml.safe_dump(values)
    )

    _assert_license_environment(result, license_value, upgrade_enabled=True)
