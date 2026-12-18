"""License checks render the local charts without a Kubernetes cluster."""

import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.enterprise

LICENSE_ENV = "INFRAHUB_LICENSE_AGREEMENT"
NEO4J_LICENSE_ENV = "NEO4J_ACCEPT_LICENSE_AGREEMENT"
# The chart does not list the values that Infrahub accepts, so it passes any
# non-empty string through, such as a value that OpsMill gives an organization.
OTHER_VALUE = "value-from-opsmill"


def _render_enterprise(
    chart: Path, values: str, neo4j_acceptance: str | None = "eval"
) -> subprocess.CompletedProcess[str]:
    """Render the chart; with neo4j_acceptance None, the chart default stays."""
    neo4j_args = []
    if neo4j_acceptance is not None:
        neo4j_args = [
            "--set-string",
            f"infrahub.neo4j.neo4j.acceptLicenseAgreement={neo4j_acceptance}",
            "--set-string",
            f"neo4jLicenseAgreement={neo4j_acceptance}",
        ]
    return subprocess.run(
        [
            "helm",
            "template",
            "license-test",
            str(chart),
            "--is-upgrade",
            *neo4j_args,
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
        pytest.param('"  "', "is empty", id="blank"),
        pytest.param("no", "is a boolean", id="unquoted-no"),
        pytest.param("yes", "is a boolean", id="unquoted-yes"),
        pytest.param("true", "is a boolean", id="boolean"),
        pytest.param("42", "is not a string", id="number"),
        pytest.param("[]", "is not a string", id="list"),
        pytest.param("{}", "is not a string", id="map"),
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
    if problem in ("is a boolean", "is not a string"):
        assert "Quote the value" in result.stderr


@pytest.mark.parametrize("license_value", ["eval", OTHER_VALUE])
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
    [("eval", OTHER_VALUE), (OTHER_VALUE, "eval"), ("eval", ""), (OTHER_VALUE, "")],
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


@pytest.mark.parametrize("license_value", ["eval", OTHER_VALUE])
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


@pytest.mark.parametrize("component", ["infrahubServer", "infrahubTaskWorker"])
def test_conflicting_license_environment_in_another_case_stops_rendering(
    staged_charts: dict[str, Path], component: str
) -> None:
    # Infrahub reads its settings regardless of the case of the variable name.
    env_key = LICENSE_ENV.lower()
    values = {
        "infrahub": {
            "licenseAgreement": "eval",
            component: {component: {"env": {env_key: OTHER_VALUE}}},
        }
    }

    result = _render_enterprise(
        staged_charts["infrahub-enterprise"], yaml.safe_dump(values)
    )

    assert result.returncode != 0
    assert (
        f"licenseAgreement and {component}.{component}.env.{env_key} "
        "set different values"
    ) in result.stderr
    assert result.stdout == ""


def test_empty_neo4j_acceptance_stops_rendering(
    staged_charts: dict[str, Path],
) -> None:
    values = {"infrahub": {"licenseAgreement": "eval"}}

    result = _render_enterprise(
        staged_charts["infrahub-enterprise"],
        yaml.safe_dump(values),
        neo4j_acceptance=None,
    )

    assert result.returncode != 0
    assert "acceptLicenseAgreement" in result.stderr
    assert result.stdout == ""


@pytest.mark.parametrize("confirmation", [None, "", "eval", True])
def test_inherited_neo4j_acceptance_is_insufficient(
    staged_charts: dict[str, Path], confirmation: str | bool | None
) -> None:
    # Helm --reuse-values can carry "yes" forward from a 1.12 chart default.
    values = {
        "infrahub": {
            "licenseAgreement": "eval",
            "neo4j": {"neo4j": {"acceptLicenseAgreement": "yes"}},
        }
    }
    if confirmation is not None:
        values["neo4jLicenseAgreement"] = confirmation

    result = _render_enterprise(
        staged_charts["infrahub-enterprise"],
        yaml.safe_dump(values),
        neo4j_acceptance=None,
    )

    assert result.returncode != 0
    assert "neo4jLicenseAgreement" in result.stderr
    assert not result.stdout


@pytest.mark.parametrize("env_value", ["yes", "", True])
def test_conflicting_neo4j_license_environment_stops_rendering(
    staged_charts: dict[str, Path], env_value: str | bool
) -> None:
    values = {
        "infrahub": {
            "licenseAgreement": "eval",
            "neo4j": {"env": {NEO4J_LICENSE_ENV: env_value}},
        }
    }

    result = _render_enterprise(
        staged_charts["infrahub-enterprise"], yaml.safe_dump(values)
    )

    assert result.returncode != 0
    assert f"infrahub.neo4j.env.{NEO4J_LICENSE_ENV}" in result.stderr
    assert "neo4jLicenseAgreement" in result.stderr
    assert not result.stdout


@pytest.mark.parametrize(
    "env", [{}, {NEO4J_LICENSE_ENV: "yes"}], ids=["unset", "matching"]
)
def test_explicit_neo4j_choice_can_differ_from_infrahub(
    staged_charts: dict[str, Path], env: dict[str, str]
) -> None:
    values = {"infrahub": {"licenseAgreement": "eval", "neo4j": {"env": env}}}

    result = _render_enterprise(
        staged_charts["infrahub-enterprise"],
        yaml.safe_dump(values),
        neo4j_acceptance="yes",
    )

    assert result.returncode == 0, result.stderr
    assert 'NEO4J_ACCEPT_LICENSE_AGREEMENT: "yes"' in result.stdout


def test_disabled_neo4j_needs_no_neo4j_acceptance(
    staged_charts: dict[str, Path],
) -> None:
    values = {
        "infrahub": {
            "licenseAgreement": "eval",
            "neo4j": {"enabled": False, "env": {NEO4J_LICENSE_ENV: "yes"}},
        }
    }

    result = _render_enterprise(
        staged_charts["infrahub-enterprise"],
        yaml.safe_dump(values),
        neo4j_acceptance=None,
    )

    assert result.returncode == 0, result.stderr
    # The Neo4j chart writes the acceptance into a ConfigMap when it renders.
    assert "NEO4J_ACCEPT_LICENSE_AGREEMENT" not in result.stdout
    _assert_license_environment(result, "eval", upgrade_enabled=False)


@pytest.mark.parametrize("upgrade_enabled", [False, True])
@pytest.mark.parametrize("with_resources", [False, True])
def test_pre_upgrade_checks_use_each_target_workload(
    staged_charts: dict[str, Path], upgrade_enabled: bool, with_resources: bool
) -> None:
    values = {
        "licenseAgreement": "Eval",
        "upgrade": {"enabled": upgrade_enabled},
        "global": {"infrahubTag": "1.13.0"},
    }
    for role, name in (("infrahubServer", "server"), ("infrahubTaskWorker", "worker")):
        values[role] = {
            role: {
                "imageRegistry": f"{name}.example.org",
                "env": {"INFRAHUB_CONFIG": f"/etc/{name}/infrahub.toml"},
                "envFromExistingSecrets": [f"{name}-env"],
                "extraVolumes": [
                    {"name": name, "configMap": {"name": f"{name}-config"}}
                ],
                "extraVolumeMounts": [{"name": name, "mountPath": f"/etc/{name}"}],
            }
        }
        if with_resources:
            values[role]["resources"] = {
                "requests": {"cpu": "1" if name == "server" else "500m"},
                "limits": {"memory": "2Gi" if name == "server" else "1Gi"},
            }

    result = _render_enterprise(
        staged_charts["infrahub-enterprise"], yaml.safe_dump({"infrahub": values})
    )
    assert result.returncode == 0, result.stderr
    workloads = {
        resource["spec"]["template"]["spec"]["containers"][0]["name"]: resource
        for resource in yaml.safe_load_all(result.stdout)
        if resource and resource["kind"] in ("Deployment", "Job")
    }
    for name, deployment in (
        ("server", "infrahub-server"),
        ("worker", "infrahub-task-worker"),
    ):
        job = workloads[f"license-{name}"]
        hook = job["metadata"]["annotations"]
        assert hook["helm.sh/hook"] == "pre-upgrade"
        if upgrade_enabled:
            migration = workloads["infrahub-upgrade"]["metadata"]["annotations"]
            assert int(hook["helm.sh/hook-weight"]) < int(
                migration["helm.sh/hook-weight"]
            )
        assert job["spec"]["backoffLimit"] == 0
        pod = job["spec"]["template"]["spec"]
        assert pod["restartPolicy"] == "Never"
        check = pod["containers"][0]
        target = workloads[deployment]["spec"]["template"]["spec"]["containers"][0]
        assert check["command"] == ["infrahub-enterprise", "license", "check"]
        for key in ("env", "envFrom", "image", "imagePullPolicy", "securityContext"):
            assert check[key] == target[key]
        if with_resources:
            assert check["resources"] == target["resources"]
        else:
            assert "resources" not in check
        assert {"name": LICENSE_ENV, "value": "Eval"} in check["env"]
        assert pod["volumes"] == [
            {"name": name, "configMap": {"name": f"{name}-config"}}
        ]
        assert check["volumeMounts"] == [{"name": name, "mountPath": f"/etc/{name}"}]
