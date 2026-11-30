"""The anonymous telemetry report of the distributed Enterprise deployment.

Runs on the deployment of the other `ha` tests: two API servers, two task workers,
two Prefect servers and three Neo4j members on three nodes. The whole deployment
runs an Infrahub Enterprise image built from opsmill/infrahub pull request 11757
(`tests.helpers.telemetry.TELEMETRY_REF`), and every Infrahub pod sends its report
to a capture service in the cluster instead of the OpsMill endpoint.

The test imports the car-dealership repository of the Infrahub backend tests, runs
a generator, an artifact generation, a Python and a Jinja2 transform through the
REST API and a proposed change, then triggers one report and compares it with the
pod settings, GraphQL and the Prefect API. Every comparison is printed as a
`TELEMETRY-CHECK` line, and the report as a `TELEMETRY-REPORT` line.

A throwaway test to check opsmill/infrahub#11757 on this layout; not meant to be merged.
"""

import asyncio
import json
import math
import time
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
import pytest
from infrahub_sdk import Config, InfrahubClient

from tests.e2e.conftest import portforward_service
from tests.helpers.ha import NAMESPACE, kubectl
from tests.helpers.telemetry import (
    ACTIVITY_SCRIPT,
    BUSY_SCRIPT,
    CAPTURE_PORT,
    CAPTURE_SERVICE,
    DEFAULT_ENDPOINT,
    PAYLOAD_FORMAT,
    REPOSITORY_NAME,
    CheckTable,
    checksum,
    expected_container_cpu,
    parse_cpu,
    parse_memory,
    parse_neo4j_bytes,
    repository_url,
    script_result,
    telemetry_env,
)
from tests.helpers.utils import INFRAHUB_ADMIN_TOKEN, wait_for_infrahub_branch_ready

pytestmark = [pytest.mark.e2e, pytest.mark.k8s, pytest.mark.ha, pytest.mark.ha_telemetry]

SERVER_SELECTOR = "service=infrahub-server"
WORKER_SELECTOR = "service=infrahub-task-worker"
PC_BRANCH = "telemetry-pc"
# The validators that send no started event, so the report always counts 0 of them.
SILENT_VALIDATORS = {"CoreDataValidator", "CoreSchemaValidator"}

# The schema of the car-dealership repository: the backend tests' CAR_SCHEMA, where
# a person is an artifact target, with a human-friendly ID so that the objects of
# the repository can refer to people and manufacturers by name.
TESTING_SCHEMA = {
    "version": "1.0",
    "nodes": [
        {
            "name": "Person",
            "namespace": "Testing",
            "label": "Person",
            "include_in_menu": True,
            "default_filter": "name__value",
            "human_friendly_id": ["name__value"],
            "inherit_from": ["CoreArtifactTarget"],
            "attributes": [
                {"name": "name", "kind": "Text", "unique": True},
                {"name": "description", "kind": "Text", "optional": True},
                {"name": "height", "kind": "Number", "optional": True},
                {"name": "age", "kind": "Number", "optional": True},
            ],
            "relationships": [
                {"name": "cars", "peer": "TestingCar", "kind": "Generic", "optional": True, "cardinality": "many"},
            ],
        },
        {
            "name": "Car",
            "namespace": "Testing",
            "label": "Car",
            "include_in_menu": True,
            "default_filter": "name__value",
            "attributes": [
                {"name": "name", "kind": "Text"},
                {"name": "description", "kind": "Text", "optional": True},
                {"name": "color", "kind": "Text"},
            ],
            "relationships": [
                {
                    "name": "owner",
                    "peer": "TestingPerson",
                    "kind": "Attribute",
                    "optional": False,
                    "cardinality": "one",
                },
                {
                    "name": "manufacturer",
                    "peer": "TestingManufacturer",
                    "kind": "Attribute",
                    "optional": False,
                    "cardinality": "one",
                    "identifier": "car__manufacturer",
                },
            ],
        },
        {
            "name": "Manufacturer",
            "namespace": "Testing",
            "label": "Manufacturer",
            "include_in_menu": True,
            "default_filter": "name__value",
            "human_friendly_id": ["name__value"],
            "attributes": [
                {"name": "name", "kind": "Text", "unique": True},
                {"name": "description", "kind": "Text", "optional": True},
            ],
            "relationships": [
                {
                    "name": "cars",
                    "peer": "TestingCar",
                    "kind": "Generic",
                    "optional": True,
                    "cardinality": "many",
                    "identifier": "car__manufacturer",
                },
                {
                    "name": "customers",
                    "peer": "TestingPerson",
                    "kind": "Generic",
                    "optional": True,
                    "cardinality": "many",
                    "identifier": "person__manufacturer",
                },
            ],
        },
        {
            "name": "Tag",
            "namespace": "Testing",
            "label": "Tag",
            "include_in_menu": True,
            "default_filter": "name__value",
            "attributes": [
                {"name": "name", "kind": "Text", "unique": True},
                {"name": "description", "kind": "Text", "optional": True},
            ],
        },
    ],
}
# What .infrahub.yml of the car-dealership repository declares.
REPOSITORY_DEFINITIONS = {
    "CoreArtifactDefinition": 5,
    "CoreCheckDefinition": 2,
    "CoreGeneratorDefinition": 4,
    "CoreTransformPython": 4,
    "CoreTransformJinja2": 2,
}


def log(message: str) -> None:
    print(f"[{datetime.now(tz=UTC).strftime('%H:%M:%S')}] {message}", flush=True)


def pods(kubeconfig: str, selector: str) -> list[dict]:
    return json.loads(kubectl(kubeconfig, "get", "pods", "-l", selector, "-o", "json"))["items"]


def container_of(pod: dict, name: str) -> dict:
    return next(container for container in pod["spec"]["containers"] if container["name"] == name)


def pod_exec(kubeconfig: str, pod: str, container: str, *command: str, input: str | None = None) -> str:
    args = ["exec", *(["-i"] if input is not None else []), pod, "-c", container, "--", *command]
    return kubectl(kubeconfig, *args, input=input, timeout=600)


def worker_pod(kubeconfig: str) -> str:
    return pods(kubeconfig, WORKER_SELECTOR)[0]["metadata"]["name"]


def busy_flow_runs(kubeconfig: str) -> list[str]:
    return script_result(
        pod_exec(kubeconfig, worker_pod(kubeconfig), "infrahub-task-worker", "python", "-", input=BUSY_SCRIPT)
    )


async def wait_until_idle(kubeconfig: str, timeout: float = 900, what: str = "work") -> None:
    """Wait until no flow run is running or waiting to run, twice in a row."""
    deadline = time.monotonic() + timeout
    quiet = 0
    busy: list[str] = []
    while time.monotonic() < deadline:
        busy = busy_flow_runs(kubeconfig)
        quiet = 0 if busy else quiet + 1
        if quiet >= 2:
            log(f"No flow run is running or waiting after the {what}")
            return
        await asyncio.sleep(10)
    raise AssertionError(f"Flow runs still busy {timeout}s after the {what}: {busy}")


async def wait_for(description: str, probe, timeout: float = 600, interval: float = 5):
    """Call ``probe`` until it returns a true value, and return that value."""
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = await probe()
        if last:
            return last
        await asyncio.sleep(interval)
    raise AssertionError(f"Timed out after {timeout}s waiting for {description}: {last}")


async def graphql(client: InfrahubClient, query: str, variables: dict | None = None, branch: str = "main") -> dict:
    return await client.execute_graphql(query=query, variables=variables, branch_name=branch)


async def count_kind(client: InfrahubClient, kind: str, branch: str = "main") -> int:
    return (await graphql(client, f"query {{ {kind} {{ count }} }}", branch=branch))[kind]["count"]


async def usage_counts(client: InfrahubClient) -> dict[str, int]:
    """The counts that the report must give for the definitions, artifacts and generator instances on main."""
    artifacts = (
        await graphql(
            client,
            "query { CoreArtifact(limit: 5000) { edges { node { id "
            "storage_id { value } object { node { id } } } } } }",
        )
    )["CoreArtifact"]["edges"]
    instances = (
        await graphql(
            client,
            "query { CoreGeneratorInstance(limit: 5000) { edges { node { id object { node { id } } } } } }",
        )
    )["CoreGeneratorInstance"]["edges"]

    def target(edge: dict) -> str | None:
        return ((edge["node"].get("object") or {}).get("node") or {}).get("id")

    generated = [edge for edge in artifacts if edge["node"]["storage_id"]["value"]]
    return {
        "CoreArtifactDefinition": await count_kind(client, "CoreArtifactDefinition"),
        "CoreCheckDefinition": await count_kind(client, "CoreCheckDefinition"),
        "CoreGeneratorDefinition": await count_kind(client, "CoreGeneratorDefinition"),
        "artifact_target": await count_kind(client, "CoreArtifactTarget"),
        "with_artifact": len({target(edge) for edge in artifacts} - {None}),
        "with_generated_artifact": len({target(edge) for edge in generated} - {None}),
        "generated_artifact": len(generated),
        "with_generator_instance": len({target(edge) for edge in instances} - {None}),
        "artifacts_total": len(artifacts),
        "generator_instances_total": len(instances),
    }


async def seed_data(client: InfrahubClient) -> dict[str, str]:
    """Load the schema, two people in the `people` group with a car each, and the repository."""
    response = await client.schema.load(schemas=[TESTING_SCHEMA], wait_until_converged=True)
    assert not response.errors, f"Schema load failed: {response.errors}"
    await wait_for(
        "the Testing schema on every API server",
        lambda: client.schema.in_sync(branch="main"),
        timeout=120,
    )

    koenigsegg = await client.create(kind="TestingManufacturer", data={"name": "Koenigsegg"})
    await koenigsegg.save()
    john = await client.create(
        kind="TestingPerson", data={"name": "John", "age": 30, "height": 175, "description": "Owns a Jesko"}
    )
    await john.save()
    jane = await client.create(
        kind="TestingPerson", data={"name": "Jane", "age": 41, "height": 165, "description": "Owns a Regera"}
    )
    await jane.save()
    for name, color, owner in (("Jesko", "Red", john), ("Regera", "Blue", jane)):
        car = await client.create(
            kind="TestingCar",
            data={
                "name": name,
                "color": color,
                "description": f"The {name} of {owner.name.value}",
                "owner": owner.id,
                "manufacturer": koenigsegg.id,
            },
        )
        await car.save()
    people = await client.create(kind="CoreStandardGroup", data={"name": "people", "members": [john.id, jane.id]})
    await people.save()

    repository = await client.create(
        kind="CoreReadOnlyRepository",
        data={"name": REPOSITORY_NAME, "location": repository_url(NAMESPACE), "ref": "main"},
    )
    await repository.save()
    log(f"Added the read-only repository {repository_url(NAMESPACE)}")

    async def definitions_imported() -> bool:
        counts = {kind: await count_kind(client, kind) for kind in REPOSITORY_DEFINITIONS}
        if counts != REPOSITORY_DEFINITIONS:
            repo = await client.get(kind="CoreReadOnlyRepository", name__value=REPOSITORY_NAME)
            status = {
                name: getattr(getattr(repo, name, None), "value", None)
                for name in ("sync_status", "operational_status", "internal_status", "commit")
            }
            log(f"Repository import: definitions {counts}, repository {status}")
            return False
        return True

    await wait_for("the import of the car-dealership repository", definitions_imported, timeout=600, interval=10)
    return {"john": john.id, "jane": jane.id, "koenigsegg": koenigsegg.id}


async def run_work(client: InfrahubClient, http: httpx.AsyncClient, ids: dict[str, str], kubeconfig: str) -> dict:
    """Run every workflow that the report counts, and return what was run."""
    await wait_until_idle(kubeconfig, what="repository import")

    # An artifact generation through the REST API, on top of the one the import started.
    definition = await client.get(kind="CoreArtifactDefinition", name__value="Ownership report")
    response = await http.post(f"/api/artifact/generate/{definition.id}", json={"nodes": []})
    assert response.status_code < 300, f"Artifact generation request failed: {response.status_code} {response.text}"
    log("Requested the generation of the artifacts of 'Ownership report'")

    # A generator run for both people.
    generator = await client.get(kind="CoreGeneratorDefinition", name__value="cartags")
    result = await graphql(
        client,
        "mutation Run($id: String!, $nodes: [String!]) { CoreGeneratorDefinitionRun("
        "data: {id: $id, nodes: $nodes}, wait_until_completion: false) { ok } }",
        variables={"id": generator.id, "nodes": [ids["john"], ids["jane"]]},
    )
    assert result["CoreGeneratorDefinitionRun"]["ok"], result
    log("Requested a run of the generator 'cartags' for John and Jane")
    await wait_until_idle(kubeconfig, what="artifact generation and generator run")

    # A Python and a Jinja2 transform through the REST API.
    transforms = {}
    for path in ("/api/transform/python/PersonWithCarsTransform", "/api/transform/jinja2/person_with_cars"):
        for attempt in range(3):
            response = await http.get(path, params={"name": "John"})
            if response.status_code == 200:
                break
            log(f"{path} answered {response.status_code} on attempt {attempt + 1}: {response.text[:300]}")
            await asyncio.sleep(10)
        assert response.status_code == 200, f"{path}: {response.status_code} {response.text}"
        assert "John" in response.text, f"{path} did not render John: {response.text}"
        transforms[path] = response.text.strip()
        log(f"{path}?name=John answered {response.text.strip()[:120]!r}")

    # A proposed change whose pipeline runs the generator, artifact and check workflows.
    await client.branch.create(branch_name=PC_BRANCH, sync_with_git=False, wait_until_completion=True)
    john = await client.get(kind="TestingPerson", id=ids["john"], branch=PC_BRANCH)
    john.height.value = 176
    await john.save()
    agera = await client.create(
        kind="TestingCar",
        branch=PC_BRANCH,
        data={
            "name": "Agera",
            "color": "Silver",
            "description": "The Agera of John",
            "owner": ids["john"],
            "manufacturer": ids["koenigsegg"],
        },
    )
    await agera.save()
    proposed_change = await client.create(
        kind="CoreProposedChange",
        data={"name": "Telemetry check", "source_branch": PC_BRANCH, "destination_branch": "main"},
    )
    await proposed_change.save()
    log(f"Created the proposed change {proposed_change.id} from {PC_BRANCH}")

    async def pipeline_done() -> list[dict] | None:
        validators = (
            await graphql(
                client,
                "query Validators($pc: [ID]) { CoreValidator(proposed_change__ids: $pc) { edges { node { "
                "__typename label { value } state { value } conclusion { value } } } } }",
                variables={"pc": [proposed_change.id]},
            )
        )["CoreValidator"]["edges"]
        rows = [
            {
                "kind": edge["node"]["__typename"],
                "label": edge["node"]["label"]["value"],
                "state": edge["node"]["state"]["value"],
                "conclusion": edge["node"]["conclusion"]["value"],
            }
            for edge in validators
        ]
        kinds = {row["kind"] for row in rows}
        done = all(row["state"] == "completed" for row in rows) and {
            "CoreArtifactValidator",
            "CoreGeneratorValidator",
            "CoreUserValidator",
        } <= kinds
        if not done:
            log(f"Pipeline validators: {rows}")
        return rows if done else None

    validators = await wait_for("the proposed change pipeline", pipeline_done, timeout=900, interval=10)
    for row in validators:
        log(f"Validator {row['kind']} '{row['label']}': {row['state']}, {row['conclusion']}")
    await wait_until_idle(kubeconfig, what="proposed change pipeline")
    return {"transforms": transforms, "proposed_change": proposed_change.id, "validators": validators}


async def capture_report(kubeconfig: str) -> list[dict]:
    async with portforward_service(
        kubeconfig, NAMESPACE, CAPTURE_PORT, name=CAPTURE_SERVICE, ready_path="/healthz"
    ) as url:
        async with httpx.AsyncClient(base_url=url, timeout=30) as http:
            response = await http.get("/captured")
            response.raise_for_status()
            return response.json()


async def trigger_report(kubeconfig: str) -> dict:
    """Run the daily telemetry flow once, and return the request the capture service got."""
    assert await capture_report(kubeconfig) == [], "The capture service got a report before the test asked for one"
    output = pod_exec(
        kubeconfig,
        worker_pod(kubeconfig),
        "infrahub-task-worker",
        "prefect",
        "deployment",
        "run",
        "anonymous_telemetry_send/anonymous_telemetry_send",
    )
    log(f"prefect deployment run: {output.strip()}")

    async def captured() -> list[dict]:
        return await capture_report(kubeconfig)

    await wait_for("the telemetry report at the capture service", captured, timeout=900, interval=10)
    # A second request would mean a retry after a failure or another report.
    await asyncio.sleep(30)
    requests = await capture_report(kubeconfig)
    assert len(requests) == 1, f"Expected one telemetry request, got {len(requests)}"
    return requests[0]


def validator_kinds(schema: dict) -> list[str]:
    return sorted(kind for kind, node in schema.items() if "CoreValidator" in (getattr(node, "inherit_from", None) or []))


async def validators_started_today(client: InfrahubClient) -> dict[str, int]:
    """Count the validators of each kind whose last start was today, from GraphQL."""
    today = datetime.now(tz=UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    edges = (
        await graphql(
            client, "query { CoreValidator(limit: 5000) { edges { node { __typename started_at { value } } } } }"
        )
    )["CoreValidator"]["edges"]
    counts: dict[str, int] = {}
    for edge in edges:
        started = edge["node"]["started_at"]["value"]
        if started and datetime.fromisoformat(started) >= today:
            counts[edge["node"]["__typename"]] = counts.get(edge["node"]["__typename"], 0) + 1
    return counts


def activity_today(kubeconfig: str, kinds: list[str]) -> dict:
    return script_result(
        pod_exec(
            kubeconfig,
            worker_pod(kubeconfig),
            "infrahub-task-worker",
            "python",
            "-",
            json.dumps(kinds),
            input=ACTIVITY_SCRIPT,
        )
    )


@dataclass
class TelemetryRun:
    request: dict
    payload: dict
    checks: CheckTable


def container_figures(kubeconfig: str, selector: str, container: str) -> dict:
    """The settings of one pod of a component and what its container sees, for the expected figures."""
    pod = pods(kubeconfig, selector)[0]
    name = pod["metadata"]["name"]
    spec = container_of(pod, container)
    node = json.loads(kubectl(kubeconfig, "get", "node", pod["spec"]["nodeName"], "-o", "json"))
    inside = pod_exec(
        kubeconfig,
        name,
        container,
        "python",
        "-c",
        "import os, pathlib; root = pathlib.Path('/sys/fs/cgroup'); "
        "print(len(os.sched_getaffinity(0))); "
        "print((root / 'cpu.max').read_text().strip() if (root / 'cpu.max').exists() else 'none'); "
        "print((root / 'memory.max').read_text().strip() if (root / 'memory.max').exists() else 'none')",
    ).split("\n")
    return {
        "pod": name,
        "node": pod["spec"]["nodeName"],
        "limits": spec.get("resources", {}).get("limits", {}),
        "requests": spec.get("resources", {}).get("requests", {}),
        "args": spec.get("args", []),
        "node_cpus": int(node["status"]["capacity"]["cpu"]),
        "node_memory": parse_memory(node["status"]["capacity"]["memory"]),
        "pinned_cpus": int(inside[0]),
        "cgroup_cpu_max": inside[1],
        "cgroup_memory_max": inside[2],
    }


def check_component(checks: CheckTable, group: str, reported: dict, figures: dict, processes: int, replicas: int):
    limit_cpu = parse_cpu(figures["limits"]["cpu"]) if "cpu" in figures["limits"] else None
    limit_memory = parse_memory(figures["limits"]["memory"]) if "memory" in figures["limits"] else None
    assigned, available = expected_container_cpu(limit_cpu, figures["node_cpus"], figures["pinned_cpus"])
    source = (
        f"pod {figures['pod']}: limits {figures['limits']}, requests {figures['requests']}; "
        f"node {figures['node']} has {figures['node_cpus']} CPUs; {figures['pinned_cpus']} CPUs in the affinity; "
        f"cgroup cpu.max '{figures['cgroup_cpu_max']}', memory.max '{figures['cgroup_memory_max']}'"
    )
    container = reported.get("per_container") or {}
    checks.add(group, "per_container.processor_assigned", container.get("processor_assigned"), assigned, source,
               note="CPU limit rounded up")
    checks.add(group, "per_container.processor_available", container.get("processor_available"), available, source,
               note="smallest of node CPUs, limit rounded down (at least 1) and affinity")
    expected_memory = limit_memory if limit_memory is not None else figures["node_memory"]
    checks.add(group, "per_container.memory_total", container.get("memory_total"), expected_memory, source,
               note="memory limit" if limit_memory is not None else "node memory")
    free = container.get("memory_available")
    checks.add(
        group,
        "per_container.memory_available",
        free,
        f"0 < value <= {expected_memory}",
        "free memory under the limit",
        matches=isinstance(free, int) and 0 < free <= expected_memory,
    )
    checks.add(group, "processes_per_container", reported.get("processes_per_container"), processes,
               f"container args {figures['args']}")
    checks.add(group, "active", reported.get("active"), processes * replicas, f"{replicas} pods x {processes} processes")
    total = reported.get("total")
    checks.add(group, "total", total, f">= {processes * replicas}", "active processes plus stopped ones remembered",
               matches=isinstance(total, int) and total >= processes * replicas)


def check_database(checks: CheckTable, database: dict, kubeconfig: str) -> None:
    pod = json.loads(kubectl(kubeconfig, "get", "pod", "neo4j-ha-1-0", "-o", "json"))
    spec = container_of(pod, "neo4j")
    node = json.loads(kubectl(kubeconfig, "get", "node", pod["spec"]["nodeName"], "-o", "json"))
    node_cpus = int(node["status"]["capacity"]["cpu"])
    node_memory = parse_memory(node["status"]["capacity"]["memory"])
    inside = pod_exec(
        kubeconfig, "neo4j-ha-1-0", "neo4j", "sh", "-c",
        "nproc; grep MemTotal /proc/meminfo; cat /sys/fs/cgroup/cpu.max /sys/fs/cgroup/memory.max 2>/dev/null || true",
    ).split("\n")
    nproc, meminfo = int(inside[0]), int(inside[1].split()[1]) * 1024
    source = (
        f"pod neo4j-ha-1-0: resources {spec.get('resources')}; node {pod['spec']['nodeName']} has {node_cpus} CPUs "
        f"and {node_memory} bytes; nproc {nproc}; MemTotal {meminfo}; cgroup {inside[2:4]}"
    )
    limits = (spec.get("resources") or {}).get("limits") or {}
    system = database.get("system_info") or {}
    expected_cpus = math.ceil(parse_cpu(limits["cpu"])) if "cpu" in limits else nproc
    checks.add("database", "system_info.processor_available", system.get("processor_available"), expected_cpus, source,
               note="the JVM sees the CPU limit, or the node's CPUs without one")
    checks.add("database", "system_info.processor_assigned", system.get("processor_assigned"), None,
               "the Neo4j values set no server.cypher.parallel.worker_limit")
    expected_memory = parse_memory(limits["memory"]) if "memory" in limits else meminfo
    checks.add("database", "system_info.memory_total", system.get("memory_total"), expected_memory, source,
               note="memory limit" if "memory" in limits else "node memory (no limit set; a request is not a limit)")
    free = system.get("memory_available")
    checks.add("database", "system_info.memory_available", free, f"0 < value <= {expected_memory}", "free memory",
               matches=isinstance(free, int) and 0 < free <= expected_memory)
    heap = system.get("memory_heap_max_size")
    checks.add("database", "system_info.memory_heap_max_size", heap, "512m", "neo4j-ha-values.yaml",
               matches=parse_neo4j_bytes(heap) == 512 * 2**20)
    pagecache = system.get("memory_pagecache_size")
    checks.add("database", "system_info.memory_pagecache_size", pagecache, "256m", "neo4j-ha-values.yaml",
               matches=parse_neo4j_bytes(pagecache) == 256 * 2**20)
    checks.add("database", "database_type", database.get("database_type"), "neo4j-enterprise", "three Enterprise members")
    checks.add("database", "len(servers)", len(database.get("servers") or []), 3, "three Neo4j members")


@pytest.fixture(scope="module")
async def telemetry_run(infrahub_ha_k8s: str, ha_telemetry: dict) -> TelemetryRun:
    kubeconfig = infrahub_ha_k8s
    checks = CheckTable()
    async with portforward_service(
        kubeconfig, NAMESPACE, 8000, label_selector=SERVER_SELECTOR, ready_path="/api/config"
    ) as url:
        await wait_for_infrahub_branch_ready(url, INFRAHUB_ADMIN_TOKEN)
        client = InfrahubClient(config=Config(address=url, api_token=INFRAHUB_ADMIN_TOKEN, timeout=120))
        async with httpx.AsyncClient(
            base_url=url, headers={"X-INFRAHUB-KEY": INFRAHUB_ADMIN_TOKEN}, timeout=300
        ) as http:
            ids = await seed_data(client)
            work = await run_work(client, http, ids, kubeconfig)
        expected_before = await usage_counts(client)
        log(f"GraphQL counts before the report: {expected_before}")
        request = await trigger_report(kubeconfig)
        expected = await usage_counts(client)
        log(f"GraphQL counts after the report: {expected}")
        kinds = validator_kinds(await client.schema.all(branch="main", refresh=True))
        started_nodes = await validators_started_today(client)

        activity = activity_today(kubeconfig, kinds)
        for _ in range(3):
            if all(
                activity["validators_started"].get(kind) == (0 if kind in SILENT_VALIDATORS else started_nodes.get(kind, 0))
                for kind in kinds
            ):
                break
            # Events reach the task manager database through Redis and a background service.
            await asyncio.sleep(20)
            activity = activity_today(kubeconfig, kinds)

    payload = json.loads(request["body"])
    data = payload.get("data") or {}
    print("TELEMETRY-REPORT " + json.dumps(payload, sort_keys=False))
    print("TELEMETRY-ACTIVITY-TODAY " + json.dumps(activity))
    print("TELEMETRY-WORK " + json.dumps(work))

    # The report itself.
    checks.add("report", "image commit", ha_telemetry["commit"], ha_telemetry["commit"], "image label",
               note=ha_telemetry["image"])
    checks.add("report", "endpoint path", request["path"], "/infrahub", ha_telemetry["endpoint"])
    checks.add("report", "payload_format", payload.get("payload_format"), PAYLOAD_FORMAT, "PR 11757 keeps the format")
    checks.add("report", "kind", payload.get("kind"), "community", "TELEMETRY_KIND")
    checks.add("report", "checksum", payload.get("checksum"), checksum(data),
               "sha256 of json.dumps(data), as send_telemetry_push computes it")
    checks.add("report", "infrahub_type", data.get("infrahub_type"), "enterprise", "Enterprise image")
    checks.add("report", "prefect.database.type", ((data.get("prefect") or {}).get("database") or {}).get("type"),
               "postgresql", "prefect-server PostgreSQL")

    # CPU and memory of each component, from the pod settings and what the containers see.
    server = container_figures(kubeconfig, SERVER_SELECTOR, "infrahub-server")
    worker = container_figures(kubeconfig, WORKER_SELECTOR, "infrahub-task-worker")
    server_args = server["args"]
    gunicorn_processes = int(server_args[server_args.index("-w") + 1]) if "-w" in server_args else 1
    server_replicas = len(pods(kubeconfig, SERVER_SELECTOR))
    worker_replicas = len(pods(kubeconfig, WORKER_SELECTOR))
    check_component(checks, "server", data.get("server") or {}, server, gunicorn_processes, server_replicas)
    check_component(checks, "task_workers", data.get("task_workers") or {}, worker, 1, worker_replicas)
    workers = data.get("workers") or {}
    server_total = (data.get("server") or {}).get("total")
    worker_total = (data.get("task_workers") or {}).get("total")
    checks.add("workers", "total", workers.get("total"),
               (server_total or 0) + (worker_total or 0), "server.total + task_workers.total")
    checks.add("workers", "active", workers.get("active"), gunicorn_processes * server_replicas + worker_replicas,
               f"{server_replicas} x {gunicorn_processes} API server processes + {worker_replicas} task workers")
    check_database(checks, data.get("database") or {}, kubeconfig)

    # Usage counts on main, from GraphQL, which must not have moved while the report ran.
    for name, value in expected.items():
        checks.add("graphql", f"{name} before and after the report", expected_before[name], value,
                   "GraphQL on main")
    features = data.get("features") or {}
    node_count = (data.get("database") or {}).get("node_count") or {}
    for kind in ("CoreArtifactDefinition", "CoreCheckDefinition", "CoreGeneratorDefinition"):
        checks.add("usage", f"features.{kind}", features.get(kind), expected[kind], f"GraphQL {kind} count on main")
    for name, source in (
        ("artifact_target", "GraphQL CoreArtifactTarget count on main"),
        ("with_artifact", "GraphQL: distinct objects of CoreArtifact on main"),
        ("with_generated_artifact", "GraphQL: distinct objects of CoreArtifact with a storage_id on main"),
        ("generated_artifact", "GraphQL: CoreArtifact with a storage_id on main"),
        ("with_generator_instance", "GraphQL: distinct objects of CoreGeneratorInstance on main"),
    ):
        checks.add("usage", f"database.node_count.{name}", node_count.get(name), expected[name], source)

    # The report covers the previous UTC day, before this cluster existed.
    activity_24h = data.get("activity_24h") or {}
    checks.add("previous_day", "activity_24h.workflow_runs", activity_24h.get("workflow_runs"), [],
               "no run before today on a fresh cluster")
    checks.add("previous_day", "activity_24h.validators_started", activity_24h.get("validators_started"),
               dict.fromkeys(kinds, 0), "no validator before today on a fresh cluster")

    # Today's window, read with the functions of the image and compared with the Prefect API.
    rows = {(row["workflow"], row["state"]): row for row in activity["workflow_runs"]}
    for row in activity["workflow_runs"]:
        checks.add("workflow_runs", f"{row['workflow']} row readable", row["state"] is not None, True,
                   "a row with null state means a failed read")
    for prefect_row in activity["prefect"]:
        key = (prefect_row["workflow"], prefect_row["state"])
        row = rows.get(key)
        if prefect_row["runs"] == 0 and row is None:
            continue
        checks.add("workflow_runs", f"{key[0]} {key[1]} runs", row and row["runs"], prefect_row["runs"],
                   "Prefect count_flow_runs, expected start today")
        if prefect_row["read"] == prefect_row["runs"]:
            expected_seconds = prefect_row["run_seconds"]
            reported_seconds = row and row["run_seconds"]
            checks.add(
                "workflow_runs",
                f"{key[0]} {key[1]} run_seconds",
                reported_seconds,
                round(expected_seconds, 2),
                "sum of estimated_run_time of the Prefect flow runs",
                matches=isinstance(reported_seconds, int) and abs(reported_seconds - expected_seconds) <= 1,
            )
    for workflow in sorted({row["workflow"] for row in activity["prefect"]}):
        completed = rows.get((workflow, "COMPLETED"))
        checks.add("workflow_runs", f"{workflow} ran", bool(completed and completed["runs"]), True,
                   "the test ran this workflow at least once")
    for kind in kinds:
        nodes = started_nodes.get(kind, 0)
        expected_count = 0 if kind in SILENT_VALIDATORS else nodes
        checks.add(
            "validators_started",
            kind,
            activity["validators_started"].get(kind),
            expected_count,
            f"{nodes} {kind} started today (GraphQL started_at)",
            note="sends no started event (documented)" if kind in SILENT_VALIDATORS else "",
        )
    for kind in ("CoreArtifactValidator", "CoreGeneratorValidator", "CoreUserValidator", "CoreRepositoryValidator"):
        checks.add("validators_started", f"{kind} started", started_nodes.get(kind, 0) > 0, True,
                   "the proposed change started this kind")

    print(checks.render())
    return TelemetryRun(request=request, payload=payload, checks=checks)


async def test_pods_report_to_the_capture_service(infrahub_ha_k8s, ha_telemetry):
    """The running Infrahub pods send their report to the capture service, never to OpsMill."""
    kubeconfig = infrahub_ha_k8s
    expected = telemetry_env(ha_telemetry["endpoint"])
    all_pods = json.loads(kubectl(kubeconfig, "get", "pods", "-o", "json"))["items"]
    checked = 0
    for pod in all_pods:
        for container in pod["spec"]["containers"]:
            if container["image"] != ha_telemetry["image"] or pod["metadata"]["labels"].get("app") in {
                "telemetry-capture",
                "git-server",
            }:
                continue
            env = {item["name"]: item.get("value") for item in container.get("env", [])}
            assert {name: env.get(name) for name in expected} == expected, (
                f"{pod['metadata']['name']}/{container['name']}: {env}"
            )
            checked += 1
    assert checked >= 6, f"Expected at least six Infrahub containers, checked {checked}"
    for selector, container in ((SERVER_SELECTOR, "infrahub-server"), (WORKER_SELECTOR, "infrahub-task-worker")):
        pod = pods(kubeconfig, selector)[0]["metadata"]["name"]
        output = pod_exec(
            kubeconfig,
            pod,
            container,
            "python",
            "-c",
            "from infrahub.config import MainSettings; settings = MainSettings(); "
            "print(settings.telemetry_endpoint, settings.telemetry_optout)",
        ).strip()
        assert output == f"{ha_telemetry['endpoint']} False", f"{pod}: {output}"
        assert DEFAULT_ENDPOINT not in output


async def test_report_format_and_checksum(telemetry_run):
    assert not telemetry_run.checks.failures("report"), telemetry_run.checks.failures("report")


async def test_cpu_and_memory_figures(telemetry_run):
    failures = [check for group in ("server", "task_workers", "database") for check in telemetry_run.checks.failures(group)]
    assert not failures, failures


async def test_worker_counts(telemetry_run):
    assert not telemetry_run.checks.failures("workers"), telemetry_run.checks.failures("workers")


async def test_usage_counts(telemetry_run):
    failures = telemetry_run.checks.failures("usage") + telemetry_run.checks.failures("graphql")
    assert not failures, failures


async def test_previous_day_activity_is_empty(telemetry_run):
    assert not telemetry_run.checks.failures("previous_day"), telemetry_run.checks.failures("previous_day")


async def test_workflow_runs_today(telemetry_run):
    assert not telemetry_run.checks.failures("workflow_runs"), telemetry_run.checks.failures("workflow_runs")


async def test_validators_started_today(telemetry_run):
    failures = telemetry_run.checks.failures("validators_started")
    assert not failures, failures
