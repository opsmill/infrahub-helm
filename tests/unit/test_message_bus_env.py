"""Render tests for the message bus settings of the infrahub chart.

They run `helm template` on a copy of the chart whose only dependency is Valkey, the chart that
the message bus settings read. They need the `helm` binary and the
network once, to download this chart. They need no vcluster. Neo4j and the Prefect server are turned
off because their charts are not in the copy.
"""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHART_DIR = Path(__file__).resolve().parents[2] / "charts" / "infrahub"
RELEASE = "infrahub"
REDIS_SERVICE = f"{RELEASE}-cache"
SERVER = f"{RELEASE}-infrahub-server"
TASK_WORKER = f"{RELEASE}-infrahub-task-worker"
UPGRADE_JOB = f"{RELEASE}-infrahub-upgrade"
DEMO_DATA_JOB = f"{RELEASE}-infrahub-demo-data-job"
WORKLOADS = (SERVER, TASK_WORKER, UPGRADE_JOB, DEMO_DATA_JOB)
# The upgrade job and the demo data job are off by default.
BASE_SETS = (
    "neo4j.enabled=false",
    "prefect-server.enabled=false",
    "upgrade.enabled=true",
    "infrahubDemoData.enabled=true",
)

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")


@pytest.fixture(scope="module")
def chart(tmp_path_factory) -> Path:
    """A copy of the chart whose only dependency is the Valkey chart, downloaded from its repository."""
    target = tmp_path_factory.mktemp("chart") / "infrahub"
    shutil.copytree(CHART_DIR, target, ignore=shutil.ignore_patterns("charts", "Chart.lock"))
    chart_yaml = yaml.safe_load((target / "Chart.yaml").read_text())
    chart_yaml["dependencies"] = [d for d in chart_yaml["dependencies"] if d["name"] == "valkey"]
    (target / "Chart.yaml").write_text(yaml.safe_dump(chart_yaml))
    updated = subprocess.run(["helm", "dependency", "update", str(target)], capture_output=True, text=True)
    assert updated.returncode == 0, updated.stderr
    return target


def render(chart: Path, *sets: str) -> list[dict]:
    cmd = ["helm", "template", RELEASE, str(chart)]
    for item in (*BASE_SETS, *sets):
        cmd.extend(["--set", item])
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return [doc for doc in yaml.safe_load_all(result.stdout) if doc]


def broker_env(docs: list[dict]) -> dict[str, list[tuple[str, str]]]:
    """The INFRAHUB_BROKER_* variables of each workload, in the order of the pod spec."""
    found = {}
    for doc in docs:
        if doc["kind"] not in {"Deployment", "Job"}:
            continue
        container = doc["spec"]["template"]["spec"]["containers"][0]
        found[doc["metadata"]["name"]] = [
            (item["name"], item["value"])
            for item in container.get("env") or []
            if item["name"].startswith("INFRAHUB_BROKER_")
        ]
    return found


def test_message_bus_runs_on_the_bundled_valkey(chart):
    env = broker_env(render(chart))
    for workload in WORKLOADS:
        assert sorted(env[workload]) == [
            ("INFRAHUB_BROKER_ADDRESS", REDIS_SERVICE),
            ("INFRAHUB_BROKER_DRIVER", "redis"),
            ("INFRAHUB_BROKER_PORT", "6379"),
        ], workload


def test_no_rabbitmq_object_is_rendered(chart):
    docs = render(chart)
    names = [f"{doc['kind']}/{doc['metadata']['name']}" for doc in docs]
    assert not [name for name in names if "message-queue" in name or "rabbitmq" in name]
    assert [name for name in names if name.startswith("StatefulSet/")] == []
    assert f"Deployment/{REDIS_SERVICE}" in names


def test_port_follows_the_valkey_service_port(chart):
    env = broker_env(render(chart, "valkey.service.port=6380"))
    for workload in WORKLOADS:
        assert ("INFRAHUB_BROKER_PORT", "6380") in env[workload], workload


def test_driver_is_set_without_the_bundled_valkey(chart):
    env = broker_env(render(chart, "valkey.enabled=false"))
    for workload in WORKLOADS:
        assert env[workload] == [("INFRAHUB_BROKER_DRIVER", "redis")], workload


@pytest.mark.parametrize(
    ("env_map", "workloads"),
    [
        ("global.env", (SERVER, TASK_WORKER, UPGRADE_JOB)),
        ("infrahubServer.infrahubServer.env", (SERVER, UPGRADE_JOB)),
        ("infrahubTaskWorker.infrahubTaskWorker.env", (TASK_WORKER,)),
        ("infrahubDemoData.env", (DEMO_DATA_JOB,)),
    ],
)
def test_env_map_replaces_the_chart_value(chart, env_map, workloads):
    env = broker_env(
        render(
            chart,
            f"{env_map}.INFRAHUB_BROKER_DRIVER=rabbitmq",
            f"{env_map}.INFRAHUB_BROKER_ADDRESS=my-broker",
            f"{env_map}.INFRAHUB_BROKER_PORT=5672",
        )
    )
    for workload in WORKLOADS:
        if workload in workloads:
            expected = [
                ("INFRAHUB_BROKER_ADDRESS", "my-broker"),
                ("INFRAHUB_BROKER_DRIVER", "rabbitmq"),
                ("INFRAHUB_BROKER_PORT", "5672"),
            ]
        else:
            expected = [
                ("INFRAHUB_BROKER_ADDRESS", REDIS_SERVICE),
                ("INFRAHUB_BROKER_DRIVER", "redis"),
                ("INFRAHUB_BROKER_PORT", "6379"),
            ]
        assert sorted(env[workload]) == expected, workload
