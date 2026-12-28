"""Render tests for the task manager of the `infrahub` chart and for the settings that every Infrahub pod gets.

The task manager comes from a copy of the upstream `prefect-server` chart in `charts/infrahub/charts`.
The tests run `helm template` on copies of the `infrahub` and `infrahub-enterprise` charts whose only dependency
is that chart. Neo4j and Valkey are turned off. They need the `helm` binary and no vcluster. They need
the network once, to download the charts that `prefect-server` depends on.
Only the `infrahub-enterprise` chart configures separate background services for the task manager.
"""

import base64
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from tests.helpers.charts import copy_chart, update_dependencies

REPOSITORY_DIR = Path(__file__).resolve().parents[2]
CHARTS_DIR = REPOSITORY_DIR / "charts"
RELEASE = "tm-test"
DATABASE_URL_VARIABLE = "PREFECT_SERVER_DATABASE_CONNECTION_URL"
DISTRIBUTED_VARIABLE = "INFRAHUB_TASK_MANAGER_DISTRIBUTED"
SIZE_VARIABLE = "INFRAHUB_SIZE"
LICENSE_VARIABLE = "INFRAHUB_LICENSE_AGREEMENT"
SERVER = "infrahub-server"
WORKER = "infrahub-task-worker"
TASK_MANAGER = "prefect-server"
BACKGROUND_SERVICES = "prefect-background-services"
UPGRADE_JOB = "infrahub-upgrade"
UPGRADE_SERVICE = f"{RELEASE}-infrahub-infrahub-upgrade"
WAIT = "wait-for-task-manager"
TASK_MANAGER_DEPLOYMENT = "infrahub-task-manager"
BACKGROUND_SERVICES_DEPLOYMENT = f"{TASK_MANAGER_DEPLOYMENT}-background-services"
DATABASE_SECRET = f"{TASK_MANAGER_DEPLOYMENT}-postgresql-connection"
DATABASE = f"{RELEASE}-task-manager-db"
# The pods that Infrahub templates deploy, and the ones that the prefect-server chart deploys.
INFRAHUB_CONTAINERS = (SERVER, WORKER, UPGRADE_JOB)
TASK_MANAGER_CONTAINERS = (TASK_MANAGER, BACKGROUND_SERVICES)
CACHE = {"INFRAHUB_CACHE_ADDRESS": "cache.example"}
CACHE_URL = {"INFRAHUB_CACHE_URL": "redis://cache.example:6379/0"}
# Connection settings of the Redis server that the task manager exchanges its messages through.
REDIS_CONNECTION = ("PREFECT_REDIS_MESSAGING_URL", "PREFECT_REDIS_MESSAGING_HOST", "PREFECT_REDIS_MESSAGING_DB")
# Size that each size preset of the infrahub-enterprise chart gives to Infrahub: its own name.
PRESET_SIZES = {
    "values.small.yaml": "small",
    "values.medium.yaml": "medium",
    "values.medium-data.yaml": "medium-data",
    "values.large.yaml": "large",
    "values.large-data.yaml": "large-data",
}
# Replicas of the task manager API and of its background services in each size preset.
PRESET_REPLICAS = {
    "values.small.yaml": (1, 1),
    "values.medium.yaml": (2, 2),
    "values.medium-data.yaml": (1, 1),
    "values.large.yaml": (4, 2),
    "values.large-data.yaml": (1, 1),
}
# Connection limit of the task manager database in each size preset.
PRESET_DATABASE_CONNECTIONS = {
    "values.small.yaml": 100,
    "values.medium.yaml": 500,
    "values.medium-data.yaml": 100,
    "values.large.yaml": 500,
    "values.large-data.yaml": 100,
}

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")


def _drop_downloaded_dependencies(chart: Path) -> None:
    chart_yaml = yaml.safe_load((chart / "Chart.yaml").read_text())
    chart_yaml["dependencies"] = [d for d in chart_yaml["dependencies"] if not d.get("repository")]
    (chart / "Chart.yaml").write_text(yaml.safe_dump(chart_yaml))


@pytest.fixture(scope="module")
def charts(tmp_path_factory) -> dict[str, Path]:
    """Copies of the infrahub chart, with only its prefect-server dependency, and of the infrahub-enterprise chart that holds it."""
    root = tmp_path_factory.mktemp("charts")
    infrahub = copy_chart(CHARTS_DIR / "infrahub", root / "infrahub")
    _drop_downloaded_dependencies(infrahub)
    update_dependencies(infrahub)
    enterprise = copy_chart(CHARTS_DIR / "infrahub-enterprise", root / "infrahub-enterprise")
    _drop_downloaded_dependencies(enterprise)
    shutil.copytree(infrahub, enterprise / "charts" / "infrahub")
    return {"infrahub": infrahub, "infrahub-enterprise": enterprise}


def _merge(base: dict, extra: dict) -> dict:
    merged = dict(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def helm_template(
    chart: Path, values: dict | None = None, values_file: Path | None = None, prefix: bool = False
) -> subprocess.CompletedProcess:
    """Run `helm template` with Neo4j and Valkey turned off. `prefix` nests the values under `infrahub`."""
    base = {name: {"enabled": False} for name in ("neo4j", "valkey")}
    merged = _merge(base, values or {})
    if prefix:
        # The enterprise chart does not render without a license value.
        merged = {"infrahub": _merge({"licenseAgreement": "eval"}, merged)}
    files = ["--values", str(values_file)] if values_file else []
    return subprocess.run(
        ["helm", "template", RELEASE, str(chart), "--namespace", "tm", *files, "--values", "-"],
        input=yaml.safe_dump(merged),
        text=True,
        capture_output=True,
        check=False,
    )


def render(chart: Path, values: dict | None = None, values_file: Path | None = None, prefix: bool = False) -> list[dict]:
    result = helm_template(chart, values, values_file, prefix)
    assert result.returncode == 0, result.stderr
    return [resource for resource in yaml.safe_load_all(result.stdout) if resource]


def render_separate_services(charts: dict[str, Path], values: dict | None = None) -> list[dict]:
    """Render the infrahub-enterprise chart with separate background services and the upgrade job.

    Valkey is turned off in these tests, so the values name a cache server.
    """
    base = {
        "global": {"env": CACHE},
        "upgrade": {"enabled": True},
        "prefect-server": {"backgroundServices": {"runAsSeparateDeployment": True}},
    }
    return render(charts["infrahub-enterprise"], _merge(base, values or {}), prefix=True)


def _separate_services_with(cache: dict, background_services: dict | None = None, **global_values: list[str]) -> dict:
    services = _merge({"runAsSeparateDeployment": True}, background_services or {})
    return {"global": {"env": cache, **global_values}, "prefect-server": {"backgroundServices": services}}


def render_error(chart: Path, values: dict, prefix: bool = False) -> str:
    result = helm_template(chart, values, prefix=prefix)
    assert result.returncode != 0, "the render passed, and a failure was expected"
    return result.stderr


def resource(resources: list[dict], kind: str, name: str) -> dict:
    matches = [r for r in resources if r["kind"] == kind and r["metadata"]["name"] == name]
    assert len(matches) == 1, f"{kind} {name}: {len(matches)} found"
    return matches[0]


def pods(resources: list[dict]) -> dict[str, dict]:
    """The pod specs of the Deployments and Jobs, by the name of their first container."""
    templates = [r["spec"]["template"]["spec"] for r in resources if r["kind"] in ("Deployment", "Job")]
    return {spec["containers"][0]["name"]: spec for spec in templates}


def container(resources: list[dict], name: str) -> dict:
    return pods(resources)[name]["containers"][0]


def environment(resources: list[dict], name: str) -> dict[str, str | dict]:
    """The `env` of the first container of a pod. A variable that reads a Secret or a field has its `valueFrom`."""
    variables = container(resources, name).get("env") or []
    names = [variable["name"] for variable in variables]
    assert len(names) == len(set(names)), f"a variable is set twice in {name}: {sorted(names)}"
    return {variable["name"]: variable.get("value", variable.get("valueFrom")) for variable in variables}


def secrets(resources: list[dict], name: str) -> list[str]:
    """The Secrets whose keys become variables of the first container of a pod, in the order of the pod spec."""
    return [source["secretRef"]["name"] for source in container(resources, name).get("envFrom") or [] if "secretRef" in source]


def database_url(resources: list[dict]) -> str:
    """The connection URL that the task manager reads from its Secret."""
    reference = environment(resources, TASK_MANAGER)[DATABASE_URL_VARIABLE]["secretKeyRef"]
    return base64.b64decode(resource(resources, "Secret", reference["name"])["data"][reference["key"]]).decode()


def app_version() -> str:
    return yaml.safe_load((CHARTS_DIR / "infrahub" / "Chart.yaml").read_text())["appVersion"]


def test_every_file_names_the_same_version_of_the_upstream_chart() -> None:
    chart = CHARTS_DIR / "infrahub"
    dependencies = yaml.safe_load((chart / "Chart.yaml").read_text())["dependencies"]
    dependency = next(d for d in dependencies if d["name"] == "prefect-server")
    source = yaml.safe_load((chart / ".upstream-source").read_text())

    copy = yaml.safe_load((chart / "charts" / "prefect-server" / "Chart.yaml").read_text())

    assert copy["version"] == dependency["version"] == str(source["ref"])


def test_prefect_server_chart_has_the_version_of_infrahub() -> None:
    """The image tag of the task manager defaults to the `appVersion` of the chart that holds its templates."""
    copy = yaml.safe_load((CHARTS_DIR / "infrahub" / "charts" / "prefect-server" / "Chart.yaml").read_text())

    assert copy["appVersion"] == app_version()


@pytest.mark.parametrize(
    ("values", "image"),
    [
        ({}, "registry.opsmill.io/opsmill/infrahub-enterprise:{version}"),
        ({"global": {"infrahubTag": "9.9.9"}}, "registry.opsmill.io/opsmill/infrahub-enterprise:9.9.9"),
        ({"global": {"infrahubImageFlavor": "avd"}}, "registry.opsmill.io/opsmill/infrahub-enterprise:{version}-avd"),
        ({"global": {"infrahubRepository": "mirror/infrahub"}}, "registry.opsmill.io/mirror/infrahub:{version}"),
    ],
    ids=["default", "tag", "flavor", "repository"],
)
def test_task_manager_runs_the_image_of_the_api_server(charts: dict[str, Path], values: dict, image: str) -> None:
    found = pods(render_separate_services(charts, values))

    expected = image.format(version=app_version())
    assert found[SERVER]["containers"][0]["image"] == expected
    for name in TASK_MANAGER_CONTAINERS:
        assert found[name]["containers"][0]["image"] == expected, name
    assert found[BACKGROUND_SERVICES]["initContainers"][0]["image"] == expected


@pytest.mark.parametrize(
    ("image", "expected"),
    [
        ({"registry": "registry.example:5000"}, "registry.example:5000/opsmill/infrahub-enterprise:{version}"),
        ({"prefectTag": "9.9.9-avd"}, "registry.opsmill.io/opsmill/infrahub-enterprise:9.9.9-avd"),
        ({"repository": "registry.example/mirror/infrahub"}, "registry.example/mirror/infrahub:{version}"),
    ],
    ids=["registry", "tag", "repository"],
)
def test_task_manager_runs_the_image_of_its_own_values(charts: dict[str, Path], image: dict, expected: str) -> None:
    values = {"prefect-server": {"global": {"prefect": {"image": image}}}}

    found = pods(render_separate_services(charts, values))

    for spec in (
        found[TASK_MANAGER]["containers"][0],
        found[BACKGROUND_SERVICES]["containers"][0],
        found[BACKGROUND_SERVICES]["initContainers"][0],
    ):
        assert spec["image"] == expected.format(version=app_version()), spec["name"]


@pytest.mark.parametrize(
    ("image", "policy", "pull_secrets"),
    [
        ({}, "Never", [{"name": "shared"}]),
        ({"pullPolicy": "Always", "pullSecrets": ["own"]}, "Always", [{"name": "own"}]),
    ],
    ids=["global", "own"],
)
def test_task_manager_pulls_its_image_with_the_global_settings(
    charts: dict[str, Path], image: dict, policy: str, pull_secrets: list[dict]
) -> None:
    values = {
        "global": {"imagePullPolicy": "Never", "imagePullSecrets": [{"name": "shared"}]},
        "prefect-server": {"global": {"prefect": {"image": image}}},
    }

    found = pods(render_separate_services(charts, values))

    for name in TASK_MANAGER_CONTAINERS:
        assert found[name]["imagePullSecrets"] == pull_secrets, name
        for spec in (*found[name]["containers"], *(found[name].get("initContainers") or [])):
            assert spec["imagePullPolicy"] == policy, (name, spec["name"])


def test_task_manager_runs_the_commands_of_infrahub(charts: dict[str, Path]) -> None:
    resources = render_separate_services(charts)

    assert container(resources, TASK_MANAGER)["args"][0] == "gunicorn"
    assert container(resources, BACKGROUND_SERVICES)["args"] == ["infrahub", "tasks", "background-services"]


def test_task_manager_uses_the_database_that_the_chart_deploys(charts: dict[str, Path]) -> None:
    resources = render_separate_services(charts)

    assert database_url(resources) == f"postgresql+asyncpg://prefect:prefect-rocks@{DATABASE}.tm:5432/server"
    for name in TASK_MANAGER_CONTAINERS:
        assert environment(resources, name)[DATABASE_URL_VARIABLE] == {
            "secretKeyRef": {"name": DATABASE_SECRET, "key": "connection-string"}
        }, name


def test_chart_deploys_postgresql_18(charts: dict[str, Path]) -> None:
    persistence = {"prefect-server": {"postgres": {"persistence": {"enabled": True}}}}

    resources = render(charts["infrahub"], persistence)

    database = resource(resources, "StatefulSet", DATABASE)
    assert [claim["metadata"]["name"] for claim in database["spec"]["volumeClaimTemplates"]] == ["data"]
    pod = database["spec"]["template"]
    assert pod["metadata"]["labels"]["infrahub/service"] == "task-manager-db"
    spec = pod["spec"]["containers"][0]
    assert spec["image"] == "docker.io/postgres:18.7"
    assert {"name": "PGDATA", "value": "/var/lib/postgresql/18/docker"} in spec["env"]
    # PostgreSQL 18 images keep each major version in a directory of its own under this path.
    assert {"name": "data", "mountPath": "/var/lib/postgresql"} in spec["volumeMounts"]
    resource(resources, "Service", DATABASE)


def test_database_user_can_create_databases(charts: dict[str, Path]) -> None:
    """infrahub-backup creates the database again when it restores it as the user of the task manager."""
    resources = render(charts["infrahub"])

    scripts = resource(resources, "ConfigMap", f"{DATABASE}-init-scripts")["data"]
    rights = "10-task-manager-user-rights.sh"
    assert "ALTER ROLE %I CREATEDB" in scripts[rights]
    # PostgreSQL runs the scripts in the order of their names, and the user has to exist first.
    assert sorted(scripts) == ["00-init-custom-user.sh", rights]


def test_task_manager_connects_as_the_superuser_without_a_user_of_its_own(charts: dict[str, Path]) -> None:
    values = {"prefect-server": {"postgres": {"customUser": {"name": ""}, "auth": {"password": "pw"}}}}

    resources = render(charts["infrahub"], values)

    assert database_url(resources) == f"postgresql+asyncpg://postgres:pw@{DATABASE}.tm:5432/postgres"


def test_database_and_task_manager_read_the_same_existing_secret(charts: dict[str, Path]) -> None:
    values = {
        "prefect-server": {"postgres": {"customUser": {"existingSecret": "database"}}, "secret": {"create": False}}
    }

    resources = render(charts["infrahub"], values)

    assert environment(resources, TASK_MANAGER)[DATABASE_URL_VARIABLE] == {
        "secretKeyRef": {"name": "database", "key": "connection-string"}
    }
    spec = resource(resources, "StatefulSet", DATABASE)["spec"]["template"]["spec"]["containers"][0]
    references = {variable["name"]: variable.get("valueFrom", {}).get("secretKeyRef") for variable in spec["env"]}
    for key in ("CUSTOM_USER", "CUSTOM_PASSWORD", "CUSTOM_DB"):
        assert references[key] == {"name": "database", "key": key}
    assert not [r for r in resources if r["kind"] == "Secret" and "custom-user" in r["metadata"]["name"]]


@pytest.mark.parametrize("chart", ["infrahub", "infrahub-enterprise"])
def test_removed_postgresql_key_stops_the_render(charts: dict[str, Path], chart: str) -> None:
    values = {"prefect-server": {"postgresql": {"enabled": False}}}

    error = render_error(charts[chart], values, prefix=chart == "infrahub-enterprise")

    assert "`prefect-server.postgresql`" in error
    assert "Upgrading from a chart version before 6.0.0" in error


@pytest.mark.parametrize(("values_file", "limit"), PRESET_DATABASE_CONNECTIONS.items(), ids=PRESET_DATABASE_CONNECTIONS)
def test_size_preset_sets_the_connection_limit_of_the_database(
    charts: dict[str, Path], values_file: str, limit: int
) -> None:
    chart = charts["infrahub-enterprise"]

    resources = render(chart, {"global": {"env": CACHE}}, chart / values_file, prefix=True)

    configuration = resource(resources, "ConfigMap", DATABASE)["data"]["postgresql.conf"]
    assert re.findall(r"^\s*max_connections\s*=\s*(\d+)", configuration, flags=re.MULTILINE) == [str(limit)]


def test_openshift_overlay_leaves_the_database_ids_to_the_cluster(charts: dict[str, Path]) -> None:
    chart = charts["infrahub-enterprise"]

    resources = render(chart, {"global": {"env": CACHE}}, chart / "values.openshift.yaml", prefix=True)

    pod = resource(resources, "StatefulSet", DATABASE)["spec"]["template"]["spec"]
    contexts = [pod.get("securityContext") or {}, *(c.get("securityContext") or {} for c in pod["containers"])]
    assert not [context for context in contexts if {"runAsUser", "runAsGroup", "fsGroup"} & set(context)]


def test_task_manager_keeps_the_labels_that_infrahub_backup_reads(charts: dict[str, Path]) -> None:
    resources = render_separate_services(charts)

    def label(name: str) -> str:
        return resource(resources, "Deployment", name)["spec"]["template"]["metadata"]["labels"]["infrahub/service"]

    assert label(TASK_MANAGER_DEPLOYMENT) == "task-manager"
    assert label(BACKGROUND_SERVICES_DEPLOYMENT) == "task-manager-background-svc"


@pytest.mark.parametrize(
    ("values", "address", "port"),
    [({}, TASK_MANAGER_DEPLOYMENT, 4200), ({"fullnameOverride": "tasks", "service": {"port": 4300}}, "tasks", 4300)],
    ids=["default", "other-name-and-port"],
)
def test_infrahub_pods_reach_the_task_manager_through_its_service(
    charts: dict[str, Path], values: dict, address: str, port: int
) -> None:
    resources = render_separate_services(charts, {"prefect-server": values})

    assert [p["port"] for p in resource(resources, "Service", address)["spec"]["ports"]] == [port]
    for name in (SERVER, WORKER, *TASK_MANAGER_CONTAINERS):
        env = environment(resources, name)
        assert (env["INFRAHUB_WORKFLOW_ADDRESS"], env["INFRAHUB_WORKFLOW_PORT"]) == (address, str(port)), name
    wait = next(c for c in pods(resources)[BACKGROUND_SERVICES]["initContainers"] if c["name"] == WAIT)
    # `-f` makes curl fail on an HTTP error status such as 503.
    assert "curl -fsS" in wait["command"][-1]
    assert f"http://{address}:{port}/api/health" in wait["command"][-1]


@pytest.mark.parametrize("port", [4200, 4300])
def test_upgrade_job_reaches_the_task_manager_through_a_service_of_its_own(charts: dict[str, Path], port: int) -> None:
    """The job runs before Helm creates the Service of the task manager when an upgrade changes the name of that Service."""
    resources = render_separate_services(charts, {"prefect-server": {"service": {"port": port}}})
    service = resource(resources, "Service", UPGRADE_SERVICE)
    job = resource(resources, "Job", UPGRADE_SERVICE)
    env = environment(resources, UPGRADE_JOB)

    assert (env["INFRAHUB_WORKFLOW_ADDRESS"], env["INFRAHUB_WORKFLOW_PORT"]) == (UPGRADE_SERVICE, str(port))
    permanent = resource(resources, "Service", TASK_MANAGER_DEPLOYMENT)["spec"]
    assert service["spec"]["selector"] == permanent["selector"]
    assert [(p["port"], p["targetPort"]) for p in service["spec"]["ports"]] == [(p["port"], p["targetPort"]) for p in permanent["ports"]]
    of_service, of_job = service["metadata"]["annotations"], job["metadata"]["annotations"]
    for annotation in ("helm.sh/hook", "helm.sh/hook-delete-policy"):
        assert of_service[annotation] == of_job[annotation]
    assert int(of_service["helm.sh/hook-weight"]) < int(of_job["helm.sh/hook-weight"])


def test_upgrade_job_uses_the_workflow_address_of_the_values(charts: dict[str, Path]) -> None:
    resources = render(
        charts["infrahub"], {"upgrade": {"enabled": True}, "global": {"env": {"INFRAHUB_WORKFLOW_ADDRESS": "tasks.example"}}}
    )

    assert environment(resources, UPGRADE_JOB)["INFRAHUB_WORKFLOW_ADDRESS"] == "tasks.example"
    assert not [r for r in resources if r["kind"] == "Service" and r["metadata"]["name"] == UPGRADE_SERVICE]


def test_workflow_address_is_not_set_without_the_task_manager(charts: dict[str, Path]) -> None:
    resources = render(charts["infrahub"], {"upgrade": {"enabled": True}, "prefect-server": {"enabled": False}})

    assert TASK_MANAGER not in pods(resources)
    assert not [r for r in resources if r["kind"] == "Service" and r["metadata"]["name"] == UPGRADE_SERVICE]
    for name in INFRAHUB_CONTAINERS:
        assert not [v for v in environment(resources, name) if v.startswith(("INFRAHUB_WORKFLOW_", "INFRAHUB_TASK_MANAGER_"))], name


def test_infrahub_pods_get_no_prefect_variable(charts: dict[str, Path]) -> None:
    """Infrahub derives the Prefect settings of its own pods.

    Kubernetes adds variables named after each Service to the pods, so no Service has a name that starts with `prefect`.
    """
    resources = render_separate_services(charts)

    for name in INFRAHUB_CONTAINERS:
        assert not [variable for variable in environment(resources, name) if variable.startswith("PREFECT_")], name
    services = [r["metadata"]["name"] for r in resources if r["kind"] == "Service"]
    assert TASK_MANAGER_DEPLOYMENT in services
    assert not [name for name in services if name.startswith("prefect")]


def test_background_services_run_in_the_task_manager_when_they_are_not_separate(charts: dict[str, Path]) -> None:
    values = {"prefect-server": {"backgroundServices": {"runAsSeparateDeployment": False}}}

    resources = render_separate_services(charts, values)

    assert BACKGROUND_SERVICES not in pods(resources)
    for name in (*INFRAHUB_CONTAINERS, TASK_MANAGER):
        env = environment(resources, name)
        assert DISTRIBUTED_VARIABLE not in env, name
        assert not [variable for variable in env if variable.startswith("PREFECT_REDIS_")], name


def test_separate_background_services_set_the_distributed_setting_on_every_pod(charts: dict[str, Path]) -> None:
    resources = render_separate_services(charts)

    for name in (*INFRAHUB_CONTAINERS, *TASK_MANAGER_CONTAINERS):
        assert environment(resources, name)[DISTRIBUTED_VARIABLE] == "true", name


def test_infrahub_connects_the_task_manager_to_its_cache_server(charts: dict[str, Path]) -> None:
    """Infrahub builds the connection from its cache settings, and a Prefect variable of the chart would replace it."""
    resources = render_separate_services(charts)

    for name in TASK_MANAGER_CONTAINERS:
        env = environment(resources, name)
        assert (env["INFRAHUB_CACHE_ADDRESS"], env["INFRAHUB_CACHE_PORT"]) == ("cache.example", "6379"), name
        assert not [v for v in env if v in REDIS_CONNECTION or v == "PREFECT_SERVER_DOCKET_URL"], name


@pytest.mark.parametrize(
    ("cache", "redis", "expected"),
    [
        ({}, {}, {}),
        (
            {"INFRAHUB_CACHE_PORT": 6380, "INFRAHUB_CACHE_USERNAME": "infrahub", "INFRAHUB_CACHE_PASSWORD": "pw"},
            {},
            {"PORT": "6380", "USERNAME": "infrahub", "PASSWORD": "pw"},
        ),
        ({"INFRAHUB_CACHE_TLS_ENABLED": True}, {}, {"SSL": "true"}),
        (
            {},
            {"existingSecret": "cache", "existingSecretPasswordKey": "password"},
            {"PASSWORD": {"secretKeyRef": {"name": "cache", "key": "password"}}},
        ),
    ],
    ids=["address", "credentials", "tls", "password-in-a-secret"],
)
def test_messages_of_the_task_manager_use_another_database_of_the_cache_server(
    charts: dict[str, Path], cache: dict, redis: dict, expected: dict
) -> None:
    messaging = {"redis": {"db": 5, **redis}, "docket": {"url": "redis://queue.example:6379/7"}}
    values = {"global": {"env": cache}, "prefect-server": {"backgroundServices": {"messaging": messaging}}}

    resources = render_separate_services(charts, values)

    prefix = "PREFECT_REDIS_MESSAGING_"
    for name in TASK_MANAGER_CONTAINERS:
        env = environment(resources, name)
        connection = {v.removeprefix(prefix): value for v, value in env.items() if v.startswith(prefix)}
        assert connection == {"HOST": "cache.example", "PORT": "6379", "SSL": "false", "DB": "5"} | expected, name
        assert env["PREFECT_SERVER_DOCKET_URL"] == "redis://queue.example:6379/7", name


def test_messages_of_the_task_manager_use_another_server(charts: dict[str, Path]) -> None:
    redis = {"host": "messages.example", "port": 6380, "existingSecret": "messages"}
    values = {"prefect-server": {"backgroundServices": {"messaging": {"redis": redis}}}}

    resources = render_separate_services(charts, values)

    for name in TASK_MANAGER_CONTAINERS:
        env = environment(resources, name)
        assert (env["PREFECT_REDIS_MESSAGING_HOST"], env["PREFECT_REDIS_MESSAGING_PORT"]) == ("messages.example", "6380"), name
        assert env["PREFECT_REDIS_MESSAGING_DB"] == "1", name
        assert env["PREFECT_REDIS_MESSAGING_PASSWORD"] == {"secretKeyRef": {"name": "messages", "key": "redis-password"}}, name


def test_global_env_reaches_every_infrahub_pod(charts: dict[str, Path]) -> None:
    values = {"global": {"env": {SIZE_VARIABLE: "large", "INFRAHUB_CACHE_PASSWORD": "secret"}}}

    resources = render_separate_services(charts, values)

    for name in (*INFRAHUB_CONTAINERS, *TASK_MANAGER_CONTAINERS):
        env = environment(resources, name)
        assert (env[SIZE_VARIABLE], env["INFRAHUB_CACHE_PASSWORD"]) == ("large", "secret"), name


def test_a_changed_database_password_restarts_the_task_manager(charts: dict[str, Path]) -> None:
    """Kubernetes does not restart a pod when a Secret changes, but it does when an annotation of the pod changes."""

    def checksums(values: dict | None) -> list[str]:
        resources = render_separate_services(charts, values)
        deployments = [resource(resources, "Deployment", n) for n in (TASK_MANAGER_DEPLOYMENT, BACKGROUND_SERVICES_DEPLOYMENT)]
        return [d["spec"]["template"]["metadata"]["annotations"]["checksum/database-connection"] for d in deployments]

    before = checksums(None)
    after = checksums({"prefect-server": {"postgres": {"customUser": {"password": "changed"}}}})
    assert before[0] == before[1]
    assert after[0] == after[1]
    assert before[0] != after[0]


def test_env_of_a_component_takes_precedence_over_global_env(charts: dict[str, Path]) -> None:
    values = {
        "global": {"env": {"INFRAHUB_LOG_LEVEL": "WARNING", "INFRAHUB_WORKFLOW_ADDRESS": "tasks.example"}},
        "infrahubTaskWorker": {"infrahubTaskWorker": {"env": {"INFRAHUB_LOG_LEVEL": "ERROR"}}},
        "prefect-server": {"server": {"env": [{"name": "INFRAHUB_LOG_LEVEL", "value": "CRITICAL"}]}},
    }

    resources = render(charts["infrahub"], values)

    # The API server and the task worker set their own log level in the values of the chart.
    assert environment(resources, SERVER)["INFRAHUB_LOG_LEVEL"] == "INFO"
    assert environment(resources, WORKER)["INFRAHUB_LOG_LEVEL"] == "ERROR"
    assert environment(resources, TASK_MANAGER)["INFRAHUB_LOG_LEVEL"] == "CRITICAL"
    for name in (SERVER, WORKER, TASK_MANAGER):
        assert environment(resources, name)["INFRAHUB_WORKFLOW_ADDRESS"] == "tasks.example", name


@pytest.mark.parametrize("variable", [LICENSE_VARIABLE, LICENSE_VARIABLE.lower()])
def test_license_agreement_in_global_env_is_set_once(charts: dict[str, Path], variable: str) -> None:
    resources = render_separate_services(charts, {"global": {"env": {variable: "eval"}}})

    for name in INFRAHUB_CONTAINERS:
        env = environment(resources, name)
        assert {key: value for key, value in env.items() if key.upper() == LICENSE_VARIABLE} == {variable: "eval"}, name


@pytest.mark.parametrize("variable", [LICENSE_VARIABLE, LICENSE_VARIABLE.lower()])
def test_license_agreement_cannot_differ_from_global_env(charts: dict[str, Path], variable: str) -> None:
    values = {"licenseAgreement": "eval", "global": {"env": {**CACHE, variable: "other"}}}

    error = render_error(charts["infrahub-enterprise"], values, prefix=True)

    assert f"licenseAgreement and global.env.{variable} set different values" in error


def test_env_of_the_task_manager_replaces_the_variables_of_the_chart(charts: dict[str, Path]) -> None:
    def cache_port(port: str) -> list[dict]:
        return [{"name": "INFRAHUB_CACHE_PORT", "value": port}]

    values = {
        "prefect-server": {
            "global": {"prefect": {"env": [{"name": "PROMETHEUS_MULTIPROC_DIR", "value": "/metrics"}]}},
            "server": {"env": cache_port("6381")},
            "backgroundServices": {"env": cache_port("6382")},
        }
    }

    resources = render_separate_services(charts, values)

    for name, port in {TASK_MANAGER: "6381", BACKGROUND_SERVICES: "6382"}.items():
        env = environment(resources, name)
        assert (env["INFRAHUB_CACHE_PORT"], env["PROMETHEUS_MULTIPROC_DIR"]) == (port, "/metrics"), name


def test_global_env_accepts_numbers_booleans_and_empty_values(charts: dict[str, Path]) -> None:
    env = {"INFRAHUB_TASK_MANAGER_A": 30, "INFRAHUB_TASK_MANAGER_B": False, SIZE_VARIABLE: None, "INFRAHUB_API_TOKEN": ""}

    resources = render_separate_services(charts, {"global": {"env": env}})

    for name in (*INFRAHUB_CONTAINERS, *TASK_MANAGER_CONTAINERS):
        found = environment(resources, name)
        assert (found["INFRAHUB_TASK_MANAGER_A"], found["INFRAHUB_TASK_MANAGER_B"]) == ("30", "false"), name
        assert not found[SIZE_VARIABLE], name
    # A token without a value is left out, so that a Secret can give it.
    for name in TASK_MANAGER_CONTAINERS:
        assert "INFRAHUB_API_TOKEN" not in environment(resources, name), name


@pytest.mark.parametrize(
    ("env", "names"),
    [
        ({SIZE_VARIABLE: "large"}, SIZE_VARIABLE),
        (
            {"INFRAHUB_CACHE_ADDRESS": "other.example", "INFRAHUB_TASK_MANAGER_FLOW_RETENTION_DAYS": 3},
            "INFRAHUB_CACHE_ADDRESS, INFRAHUB_TASK_MANAGER_FLOW_RETENTION_DAYS",
        ),
        (CACHE_URL, "INFRAHUB_CACHE_URL"),
        ({"INFRAHUB_CACHE_PASSWORD": "do-not-print"}, "INFRAHUB_CACHE_PASSWORD"),
    ],
    ids=["size", "address-and-retention", "url", "password"],
)
def test_settings_that_only_the_api_server_has_stop_the_render(charts: dict[str, Path], env: dict, names: str) -> None:
    values = _merge(_separate_services_with(CACHE), {"infrahubServer": {"infrahubServer": {"env": env}}})

    error = render_error(charts["infrahub-enterprise"], values, prefix=True)

    assert f"must have the same value for {names}. Set these variables in global.env" in error
    assert "do-not-print" not in error


def test_cache_settings_of_the_api_server_do_not_matter_without_separate_background_services(charts: dict[str, Path]) -> None:
    values = {"infrahubServer": {"infrahubServer": {"env": {"INFRAHUB_CACHE_ADDRESS": "cache.example"}}}}

    assert environment(render(charts["infrahub"], values), SERVER)["INFRAHUB_CACHE_ADDRESS"] == "cache.example"


def test_secrets_reach_the_pods_in_the_order_of_their_precedence(charts: dict[str, Path]) -> None:
    values = {
        "global": {"envFromExistingSecrets": ["shared"]},
        "infrahubServer": {"infrahubServer": {"envFromExistingSecrets": ["server"]}},
        "infrahubTaskWorker": {"infrahubTaskWorker": {"envFromExistingSecrets": ["worker"]}},
        "prefect-server": {"server": {"extraEnvVarsSecret": "task-manager"}},
    }

    resources = render(charts["infrahub"], values)

    assert secrets(resources, SERVER) == ["shared", "server"]
    assert secrets(resources, WORKER) == ["shared", "worker"]
    assert secrets(resources, TASK_MANAGER) == ["shared", "task-manager"]


def test_task_manager_uses_another_postgresql_server(charts: dict[str, Path]) -> None:
    connection = {"host": "pg-rw.database.svc", "port": "5432", "database": "prefect", "username": "infrahub", "password": "pw"}
    values = {"prefect-server": {"postgres": {"enabled": False}, "secret": connection}}

    resources = render(charts["infrahub"], values)

    assert database_url(resources) == "postgresql+asyncpg://infrahub:pw@pg-rw.database.svc:5432/prefect"
    assert not [r for r in resources if r["kind"] == "StatefulSet"]


@pytest.mark.parametrize(
    ("cache", "redis", "message"),
    [
        ({}, {}, "must have the same value for INFRAHUB_CACHE_ADDRESS. Set these variables in global.env"),
        (CACHE_URL, {"db": 5}, "backgroundServices.messaging.redis.url"),
        (CACHE, {"existingSecret": "messages"}, "Set backgroundServices.messaging.redis.host"),
    ],
    ids=["no-cache-server", "database-of-a-url", "secret-without-a-host"],
)
def test_separate_background_services_without_a_usable_cache_server_stop_the_render(
    charts: dict[str, Path], cache: dict, redis: dict, message: str
) -> None:
    values = _separate_services_with(cache, {"messaging": {"redis": redis}})

    assert message in render_error(charts["infrahub-enterprise"], values, prefix=True)


@pytest.mark.parametrize(
    "values",
    [
        _separate_services_with(CACHE_URL),
        _separate_services_with(CACHE_URL, {"messaging": {"redis": {"url": "redis://cache.example:6379/5"}}}),
        _separate_services_with({**CACHE, "INFRAHUB_CACHE_TLS_ENABLED": "true"}),
        _separate_services_with({}, envFromExistingSecrets=["cache-settings"]),
        _separate_services_with({}, {"extraEnvVarsSecret": "cache-settings"}),
    ],
    ids=["url", "url-of-another-database", "tls", "settings-in-a-shared-secret", "settings-in-a-secret"],
)
def test_separate_background_services_with_a_usable_cache_server_render(charts: dict[str, Path], values: dict) -> None:
    assert BACKGROUND_SERVICES in pods(render(charts["infrahub-enterprise"], values, prefix=True))


def test_infrahub_chart_runs_the_background_services_in_the_task_manager(charts: dict[str, Path]) -> None:
    resources = render(charts["infrahub"], {"global": {"env": CACHE}})

    assert BACKGROUND_SERVICES not in pods(resources)
    assert DISTRIBUTED_VARIABLE not in environment(resources, TASK_MANAGER)


def test_infrahub_chart_names_the_enterprise_chart_for_separate_background_services(charts: dict[str, Path]) -> None:
    arguments = {"args": ["infrahub", "tasks", "background-services"]}
    for values in (_separate_services_with(CACHE), _separate_services_with(CACHE, arguments)):
        assert "Use the infrahub-enterprise chart" in render_error(charts["infrahub"], values)


@pytest.mark.parametrize("values_file", list(PRESET_SIZES))
def test_enterprise_presets_set_the_size_and_the_replicas(charts: dict[str, Path], values_file: str) -> None:
    chart = charts["infrahub-enterprise"]
    values = {"global": {"env": CACHE}, "upgrade": {"enabled": True}}

    resources = render(chart, values, values_file=chart / values_file, prefix=True)

    for name in (*INFRAHUB_CONTAINERS, *TASK_MANAGER_CONTAINERS):
        env = environment(resources, name)
        assert env[SIZE_VARIABLE] == PRESET_SIZES[values_file], name
        assert env[DISTRIBUTED_VARIABLE] == "true", name
    names = (TASK_MANAGER_DEPLOYMENT, BACKGROUND_SERVICES_DEPLOYMENT)
    assert tuple(resource(resources, "Deployment", n)["spec"]["replicas"] for n in names) == PRESET_REPLICAS[values_file]


@pytest.mark.parametrize("values_file", [None, *PRESET_SIZES, "values.openshift.yaml"], ids=lambda name: name or "values.yaml")
def test_enterprise_task_manager_runs_the_enterprise_image(charts: dict[str, Path], values_file: str | None) -> None:
    chart = charts["infrahub-enterprise"]

    resources = render(chart, {"global": {"env": CACHE}}, values_file=chart / values_file if values_file else None, prefix=True)

    for name in set(TASK_MANAGER_CONTAINERS) & set(pods(resources)):
        assert container(resources, name)["image"] == f"registry.opsmill.io/opsmill/infrahub-enterprise:{app_version()}", name
