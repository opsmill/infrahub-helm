"""Settings and checks of the telemetry test of the HA deployment.

The deployment sends its anonymous telemetry report to a capture service in the
cluster, never to the OpsMill endpoint: that endpoint blocks an IP address for an
hour after more than one request a minute.
"""

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any

import yaml

# The pull request of opsmill/infrahub under test and the commit that was its head
# when this test was written. INFRAHUB_TELEMETRY_REF picks another ref, for example
# refs/pull/11757/head for the current head.
TELEMETRY_PR = "11757"
TELEMETRY_REF = "2071cc9c8a7cbeaecd2e2cf2a9f5151b4e3f465f"
PAYLOAD_FORMAT = "20260628"
DEFAULT_ENDPOINT = "https://telemetry.opsmill.cloud/infrahub"

CAPTURE_SERVICE = "telemetry-capture"
CAPTURE_PORT = 8080
GIT_SERVICE = "git-server"
GIT_PORT = 8080
REPOSITORY_NAME = "car-dealership"


def capture_url(namespace: str) -> str:
    return f"http://{CAPTURE_SERVICE}.{namespace}.svc.cluster.local:{CAPTURE_PORT}/infrahub"


def repository_url(namespace: str) -> str:
    return f"http://{GIT_SERVICE}.{namespace}.svc.cluster.local:{GIT_PORT}/{REPOSITORY_NAME}.git"


# CPU and memory of each Infrahub container. The API server limit is not a whole
# number of CPUs, so the report must round it up for the assigned CPUs and down for
# the usable CPUs. The requests stay small so that they do not change where the
# pods are scheduled.
SERVER_RESOURCES = {
    "requests": {"cpu": "250m", "memory": "512Mi"},
    "limits": {"cpu": "1500m", "memory": "3Gi"},
}
TASK_WORKER_RESOURCES = {
    "requests": {"cpu": "250m", "memory": "512Mi"},
    "limits": {"cpu": "2", "memory": "4Gi"},
}


def telemetry_env(endpoint: str) -> dict[str, str]:
    return {"INFRAHUB_TELEMETRY_OPTOUT": "false", "INFRAHUB_TELEMETRY_ENDPOINT": endpoint}


def split_image(image: str) -> tuple[str, str, str]:
    """Split ``registry/repository:tag`` into its three parts."""
    reference, _, tag = image.rpartition(":")
    registry, _, repository = reference.partition("/")
    if not reference or not tag or "/" in tag or not repository:
        raise ValueError(f"image reference '{image}' is not registry/repository:tag")
    return registry, repository, tag


def telemetry_values(image: str, endpoint: str) -> dict:
    """Values of the infrahub-enterprise chart that run the image under test and send its report to ``endpoint``."""
    registry, repository, tag = split_image(image)
    env = telemetry_env(endpoint)
    return {
        "infrahub": {
            "global": {"infrahubRepository": repository, "infrahubTag": tag},
            "infrahubServer": {
                "resources": SERVER_RESOURCES,
                "infrahubServer": {"imageRegistry": registry, "env": env},
            },
            "infrahubTaskWorker": {
                "resources": TASK_WORKER_RESOURCES,
                "infrahubTaskWorker": {"imageRegistry": registry, "env": env},
            },
            "prefect-server": {
                "global": {
                    "prefect": {
                        "image": {
                            "repository": f"{registry}/{repository}",
                            "prefectTag": tag,
                            "pullPolicy": "IfNotPresent",
                        }
                    }
                },
                # This list replaces the one of the chart, so it repeats its entry.
                "server": {
                    "env": [
                        {"name": "PREFECT_UI_SERVE_BASE", "value": "/"},
                        *({"name": name, "value": value} for name, value in env.items()),
                    ]
                },
            },
        }
    }


@dataclass
class RenderedContainer:
    workload: str
    container: str
    image: str
    env: dict[str, str]


def infrahub_containers(manifests: str, image: str) -> list[RenderedContainer]:
    """List the containers of the rendered chart that run ``image``, with their literal environment."""
    containers = []
    for document in yaml.safe_load_all(manifests):
        if not document or document.get("kind") not in {
            "Deployment",
            "StatefulSet",
            "DaemonSet",
            "Job",
            "CronJob",
            "Pod",
        }:
            continue
        spec = document.get("spec", {})
        if document["kind"] == "CronJob":
            spec = spec.get("jobTemplate", {}).get("spec", {})
        pod = spec.get("template", {}).get("spec", spec)
        for container in pod.get("initContainers", []) + pod.get("containers", []):
            if container.get("image") != image:
                continue
            env = {item["name"]: item.get("value") for item in container.get("env", [])}
            containers.append(
                RenderedContainer(
                    workload=f"{document['kind']}/{document['metadata']['name']}",
                    container=container["name"],
                    image=container["image"],
                    env=env,
                )
            )
    return containers


def check_rendered_telemetry(manifests: str, image: str, endpoint: str) -> list[RenderedContainer]:
    """Fail unless every container of the image sends its report to ``endpoint``.

    Raises:
        AssertionError: A container of the image keeps the default endpoint or opts in
            without the capture endpoint, the default endpoint appears anywhere in the
            rendered chart, or the API server or the task worker runs another image.

    """
    if DEFAULT_ENDPOINT in manifests:
        raise AssertionError(f"The rendered chart contains the default endpoint {DEFAULT_ENDPOINT}")
    containers = infrahub_containers(manifests, image)
    workloads = {container.workload for container in containers}
    for required in ("infrahub-server", "infrahub-task-worker", "prefect-server"):
        if not any(workload.startswith("Deployment/") and workload.endswith(required) for workload in workloads):
            raise AssertionError(f"No {required} Deployment runs {image}: {sorted(workloads)}")
    for container in containers:
        expected = telemetry_env(endpoint)
        actual = {name: container.env.get(name) for name in expected}
        if actual != expected:
            raise AssertionError(
                f"{container.workload} container {container.container} has the telemetry settings {actual}, "
                f"expected {expected}"
            )
    return containers


def checksum(data: dict) -> str:
    """The checksum of the report, computed the way ``send_telemetry_push`` computes it."""
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


_CPU = re.compile(r"^(\d+(?:\.\d+)?)(m?)$")
_MEMORY_UNITS = {
    "": 1,
    "Ki": 2**10,
    "Mi": 2**20,
    "Gi": 2**30,
    "Ti": 2**40,
    "k": 10**3,
    "M": 10**6,
    "G": 10**9,
    "T": 10**12,
}
_MEMORY = re.compile(r"^(\d+(?:\.\d+)?)(Ki|Mi|Gi|Ti|k|M|G|T|)$")
# How Neo4j writes a byte setting, for example 512.00MiB, or 536870912 without a unit.
_NEO4J_BYTES = re.compile(r"^(\d+(?:\.\d+)?)\s*(B|KiB|MiB|GiB|TiB|k|K|m|M|g|G|)$")
_NEO4J_UNITS = {
    "": 1,
    "B": 1,
    "KiB": 2**10,
    "MiB": 2**20,
    "GiB": 2**30,
    "TiB": 2**40,
    "k": 2**10,
    "K": 2**10,
    "m": 2**20,
    "M": 2**20,
    "g": 2**30,
    "G": 2**30,
}


def parse_cpu(quantity: str) -> float:
    """Turn a Kubernetes CPU quantity such as ``1500m`` or ``2`` into a number of CPUs."""
    match = _CPU.match(str(quantity))
    if not match:
        raise ValueError(f"Not a CPU quantity: {quantity!r}")
    value = float(match.group(1))
    return value / 1000 if match.group(2) else value


def parse_memory(quantity: str) -> int:
    """Turn a Kubernetes memory quantity such as ``3Gi`` or ``65843812Ki`` into bytes."""
    match = _MEMORY.match(str(quantity))
    if not match:
        raise ValueError(f"Not a memory quantity: {quantity!r}")
    return int(float(match.group(1)) * _MEMORY_UNITS[match.group(2)])


def parse_neo4j_bytes(text: str | None) -> int | None:
    """Turn a Neo4j byte setting such as ``512.00MiB`` into bytes, ``None`` when unset."""
    if text is None:
        return None
    match = _NEO4J_BYTES.match(text.strip())
    if not match:
        raise ValueError(f"Not a Neo4j byte setting: {text!r}")
    return int(round(float(match.group(1)) * _NEO4J_UNITS[match.group(2)]))


def expected_container_cpu(limit: float | None, node_cpus: int, pinned_cpus: int | None) -> tuple[int | None, int]:
    """The assigned and usable CPUs that the report must give for a container.

    The assigned CPUs are the limit rounded up, ``None`` without a limit. The usable
    CPUs are the smallest of the node's CPUs, the limit rounded down but at least 1,
    and the CPUs the process is pinned to.
    """
    assigned = None if limit is None else math.ceil(limit)
    candidates = [node_cpus]
    if limit is not None:
        candidates.append(max(1, math.floor(limit)))
    if pinned_cpus is not None:
        candidates.append(pinned_cpus)
    return assigned, min(candidates)


@dataclass
class Check:
    """One figure of the report compared with the value the deployment or GraphQL gives."""

    group: str
    figure: str
    reported: Any
    expected: Any
    source: str
    matches: bool | None = None
    note: str = ""

    def __post_init__(self) -> None:
        if self.matches is None:
            self.matches = self.reported == self.expected


@dataclass
class CheckTable:
    checks: list[Check] = field(default_factory=list)

    def add(self, group: str, figure: str, reported: Any, expected: Any, source: str, **kwargs: Any) -> Check:
        check = Check(group=group, figure=figure, reported=reported, expected=expected, source=source, **kwargs)
        self.checks.append(check)
        return check

    def failures(self, group: str | None = None) -> list[Check]:
        return [check for check in self.checks if not check.matches and group in (None, check.group)]

    def render(self) -> str:
        lines = ["TELEMETRY-CHECK | group | figure | reported | expected | source | result | note"]
        for check in self.checks:
            result = "match" if check.matches else "MISMATCH"
            lines.append(
                "TELEMETRY-CHECK | "
                + " | ".join(
                    [
                        check.group,
                        check.figure,
                        json.dumps(check.reported),
                        json.dumps(check.expected),
                        check.source,
                        result,
                        check.note,
                    ]
                )
            )
        return "\n".join(lines)


# Runs inside a task-worker pod with `python -`: the telemetry functions of the image
# under test read the task manager over the window of today, and the Prefect API
# counts the same flow runs, so the two can be compared. argv[1] is a JSON list of
# the validator kinds.
ACTIVITY_SCRIPT = r'''
import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta

from prefect.client.orchestration import get_client
from prefect.client.schemas.filters import (
    FlowFilter,
    FlowFilterName,
    FlowRunFilter,
    FlowRunFilterExpectedStartTime,
    FlowRunFilterState,
    FlowRunFilterStateType,
)
from prefect.types import DateTime

from infrahub.telemetry.task_manager import (
    REPORTED_RUN_STATES,
    REPORTED_WORKFLOW_NAMES,
    count_started_validators,
    gather_workflow_runs,
)
from infrahub.telemetry.utils import inclusive_end


async def main() -> None:
    kinds = json.loads(sys.argv[1])
    window_start = datetime.now(tz=UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    window_end = window_start + timedelta(days=1)
    after = DateTime.fromisoformat(window_start.isoformat())
    before = DateTime.fromisoformat(inclusive_end(window_end).isoformat())
    async with get_client() as client:
        rows = await gather_workflow_runs(
            client=client, window_start=window_start, window_end=window_end, read_deadline_seconds=60.0
        )
        validators = await count_started_validators(
            client=client,
            read_kinds=lambda: kinds,
            window_start=window_start,
            window_end=window_end,
            read_deadline_seconds=60.0,
        )
        prefect_rows = []
        for workflow in REPORTED_WORKFLOW_NAMES:
            flow_filter = FlowFilter(name=FlowFilterName(any_=[workflow]))
            for state_type, state in REPORTED_RUN_STATES.items():
                run_filter = FlowRunFilter(
                    expected_start_time=FlowRunFilterExpectedStartTime(after_=after, before_=before),
                    state=FlowRunFilterState(type=FlowRunFilterStateType(any_=[state_type])),
                )
                count = await client.count_flow_runs(flow_filter=flow_filter, flow_run_filter=run_filter)
                runs = await client.read_flow_runs(flow_filter=flow_filter, flow_run_filter=run_filter, limit=200)
                prefect_rows.append(
                    {
                        "workflow": workflow,
                        "state": state.value,
                        "runs": count,
                        "read": len(runs),
                        "run_seconds": sum(run.estimated_run_time.total_seconds() for run in runs),
                    }
                )
    print(
        "RESULT "
        + json.dumps(
            {
                "window_start": window_start.isoformat(),
                "window_end": window_end.isoformat(),
                "workflow_runs": [row.model_dump(mode="json") for row in rows],
                "validators_started": validators,
                "prefect": prefect_rows,
            }
        )
    )


asyncio.run(main())
'''

# Runs inside a task-worker pod: the flow runs that are still running or waiting to
# run now. The runs of the workflows that run on a schedule (every minute for some)
# never stop coming, so they are left out, as is a run scheduled for later.
BUSY_SCRIPT = r'''
import asyncio
import json
from datetime import UTC, datetime, timedelta

from prefect.client.orchestration import get_client
from prefect.client.schemas.filters import (
    FlowFilter,
    FlowFilterId,
    FlowRunFilter,
    FlowRunFilterState,
    FlowRunFilterStateType,
)
from prefect.client.schemas.objects import StateType

PERIODIC = {
    "anonymous_telemetry_send",
    "clean-up-deadlocks",
    "crash-zombie-flow-runs",
    "git-read-only-repositories-check-refs",
    "git_repositories_sync",
    "merge-watcher",
    "webhook-configure",
}


async def main() -> None:
    soon = datetime.now(tz=UTC) + timedelta(seconds=30)
    async with get_client() as client:
        runs = await client.read_flow_runs(
            flow_run_filter=FlowRunFilter(
                state=FlowRunFilterState(
                    type=FlowRunFilterStateType(
                        any_=[StateType.RUNNING, StateType.PENDING, StateType.SCHEDULED, StateType.CANCELLING]
                    )
                )
            ),
            limit=200,
        )
        runs = [
            run
            for run in runs
            if not run.auto_scheduled
            and (run.state_type != StateType.SCHEDULED or (run.expected_start_time and run.expected_start_time <= soon))
        ]
        names = {}
        if runs:
            flows = await client.read_flows(flow_filter=FlowFilter(id=FlowFilterId(any_=[run.flow_id for run in runs])))
            names = {flow.id: flow.name for flow in flows}
        busy = [
            f"{names.get(run.flow_id)}: {run.name} ({run.state_type.value})"
            for run in runs
            if names.get(run.flow_id) not in PERIODIC
        ]
    print("RESULT " + json.dumps(busy))


asyncio.run(main())
'''


def script_result(output: str) -> Any:
    """Return the JSON that an in-pod script printed after ``RESULT``."""
    for line in reversed(output.splitlines()):
        if line.startswith("RESULT "):
            return json.loads(line[len("RESULT ") :])
    raise AssertionError(f"The script printed no result:\n{output[-3000:]}")
