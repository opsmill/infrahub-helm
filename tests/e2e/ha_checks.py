"""Checks that the HA test modules run on their own deployment."""

import asyncio
import json
import time
import uuid
from contextlib import asynccontextmanager

import httpx

from tests.e2e.conftest import portforward_pod, portforward_service, wait_for_workloads
from tests.helpers.ha import (
    MEMBERS,
    NAMESPACE,
    RETRYABLE_ERRORS,
    command_error,
    data_claim,
    kubectl,
    member_pod,
    pod_summary,
    wait_for_marker_write,
    wait_for_recovered_data,
    wait_for_topology,
    writer_member,
)
from tests.helpers.ha_services import (
    MINIO_MEMBERS,
    MINIO_STATEFULSET,
    VALKEY_STATEFULSET,
    SPREAD_PODS,
    pod_restarts,
    postgres_instances,
    postgres_status,
    wait_for_postgres,
    wait_for_postgres_markers,
    wait_for_valkey_master,
    wait_for_valkey_replica,
    write_postgres_marker,
)
from tests.helpers.utils import (
    INFRAHUB_ADMIN_TOKEN,
    read_infrahub_object,
    seed_infrahub_data,
    store_infrahub_object,
    verify_infrahub_data,
    wait_for_infrahub_branch_ready,
)


@asynccontextmanager
async def infrahub_api(kubeconfig: str):
    async with portforward_service(
        kubeconfig,
        NAMESPACE,
        8000,
        label_selector="service=infrahub-server",
        ready_path="/api/config",
    ) as url:
        yield url


async def check_writer_loss_and_recovery(kubeconfig: str) -> None:
    """Stop the writer of the neo4j database, use Infrahub while it is absent, then restart it."""
    async with portforward_service(
        kubeconfig,
        NAMESPACE,
        8000,
        label_selector="service=infrahub-server",
        ready_path="/api/config",
    ) as url:
        # Branch creation exercises a registered Prefect deployment, not just HTTP readiness.
        await wait_for_infrahub_branch_ready(url, INFRAHUB_ADMIN_TOKEN)
        original = await seed_infrahub_data(url, INFRAHUB_ADMIN_TOKEN)
        await verify_infrahub_data(url, INFRAHUB_ADMIN_TOKEN, original)
        original_probe, outage_probe = str(uuid.uuid4()), str(uuid.uuid4())
        await wait_for_marker_write(kubeconfig, original_probe)
        pods = {member: member_pod(kubeconfig, member) for member in MEMBERS}
        claims = {member: data_claim(kubeconfig, pods[member]) for member in MEMBERS}
        # Read the writer right before the scale, since leadership can move at any time.
        writer = writer_member(await wait_for_topology(kubeconfig))
        survivor = next(member for member in MEMBERS if member != writer)
        original_pod, original_claim = pods[writer], claims[writer]
        try:
            kubectl(kubeconfig, "scale", "statefulset", writer, "--replicas=0")
            kubectl(
                kubeconfig, "wait", "--for=delete", f"pod/{writer}-0", "--timeout=180s"
            )
            surviving_topology = await wait_for_topology(
                kubeconfig, member=survivor, online_members=2, absent=writer
            )
            print(
                f"Removed the writer {writer}; "
                f"the new writer is {writer_member(surviving_topology)}"
            )
            # The writer stays absent for these operations; its automatic pod restart
            # cannot hide an inability to elect a replacement and serve writes.
            await wait_for_infrahub_branch_ready(url, INFRAHUB_ADMIN_TOKEN)
            await verify_infrahub_data(url, INFRAHUB_ADMIN_TOKEN, original)
            during_outage = await seed_infrahub_data(url, INFRAHUB_ADMIN_TOKEN)
            await verify_infrahub_data(url, INFRAHUB_ADMIN_TOKEN, during_outage)
            await wait_for_marker_write(
                kubeconfig, outage_probe, member=survivor, online_members=2, absent=writer
            )
            assert not kubectl(
                kubeconfig,
                "get",
                "pod",
                f"{writer}-0",
                "--ignore-not-found",
                "-o",
                "name",
            ).strip(), f"{writer} came back before the checks without it ended"
        finally:
            kubectl(kubeconfig, "scale", "statefulset", writer, "--replicas=1")
        wait_for_workloads(namespace=NAMESPACE, kubeconfig=kubeconfig)
        await wait_for_topology(kubeconfig)
        await verify_infrahub_data(url, INFRAHUB_ADMIN_TOKEN, original)
        await verify_infrahub_data(url, INFRAHUB_ADMIN_TOKEN, during_outage)
        recovered_pod = member_pod(kubeconfig, writer)
        assert recovered_pod["metadata"]["uid"] != original_pod["metadata"]["uid"], (
            f"{writer} was not restarted"
        )
        assert data_claim(kubeconfig, recovered_pod) == original_claim, (
            f"{writer} does not use the data volume it had before it stopped"
        )
        await wait_for_recovered_data(
            kubeconfig, writer, [original_probe, outage_probe]
        )


def _assert_not_restarted(kubeconfig: str, before: dict, component: str) -> None:
    after = pod_restarts(kubeconfig)
    changed = {
        name: (before.get(name), after.get(name))
        for name in before.keys() | after.keys()
        if before.get(name) != after.get(name)
    }
    assert not changed, (
        f"Pods of Infrahub or Prefect were replaced or restarted during the {component} "
        f"failover, as (UID, restarts) before and after: {changed}"
    )


async def check_valkey_master_loss_and_recovery(kubeconfig: str) -> None:
    """Delete the Valkey master pod, as the guide does to validate a Redis Sentinel failover.

    The guide states that Infrahub then follows the promoted master without a
    restart of its pods, and so do Prefect messaging and Docket.
    """
    async with infrahub_api(kubeconfig) as url:
        await wait_for_infrahub_branch_ready(url, INFRAHUB_ADMIN_TOKEN)
        original = await seed_infrahub_data(url, INFRAHUB_ADMIN_TOKEN)
        master = await wait_for_valkey_master(kubeconfig)
        before = pod_restarts(kubeconfig)
        # The pre-stop hook of the chart asks Sentinel to fail over before the master stops.
        kubectl(kubeconfig, "delete", "pod", master, "--timeout=180s")
        promoted = await wait_for_valkey_master(kubeconfig, replicas=1, previous=master)
        print(f"Deleted the Valkey master {master}; Sentinel promoted {promoted}")

        # Branch creation takes a lock, runs a Prefect flow and stores its result in Valkey.
        await wait_for_infrahub_branch_ready(url, INFRAHUB_ADMIN_TOKEN)
        await verify_infrahub_data(url, INFRAHUB_ADMIN_TOKEN, original)
        after_failover = await seed_infrahub_data(url, INFRAHUB_ADMIN_TOKEN)
        await verify_infrahub_data(url, INFRAHUB_ADMIN_TOKEN, after_failover)

        kubectl(kubeconfig, "rollout", "status", f"statefulset/{VALKEY_STATEFULSET}", "--timeout=300s")
        current = await wait_for_valkey_master(kubeconfig, replicas=2)
        await wait_for_valkey_replica(kubeconfig, master, current)
        await wait_for_infrahub_branch_ready(url, INFRAHUB_ADMIN_TOKEN)
        for data in (original, after_failover):
            await verify_infrahub_data(url, INFRAHUB_ADMIN_TOKEN, data)
    print(pod_summary(kubeconfig))
    _assert_not_restarted(kubeconfig, before, "Valkey")


async def _wait_for_postgres_marker_write(kubeconfig: str, marker: str, timeout: int = 180) -> None:
    """Write through the instance that is the primary now, since a failover can move it."""
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            write_postgres_marker(kubeconfig, postgres_status(kubeconfig)["currentPrimary"], marker)
            return
        except (*RETRYABLE_ERRORS, KeyError) as exc:
            last = command_error(exc) if isinstance(exc, RETRYABLE_ERRORS) else repr(exc)
        await asyncio.sleep(5)
    raise AssertionError(f"Could not write the PostgreSQL marker {marker}: {last}")


async def check_postgresql_primary_loss_and_recovery(kubeconfig: str) -> None:
    """Stop the primary of the task manager database abruptly, then run workflows on its replacement.

    A graceful delete is not used: CloudNativePG then runs a smart shutdown,
    which refuses new connections and waits for the open sessions to end. They
    did not end in this deployment, so the failover started only after
    `smartShutdownTimeout`, 180 seconds by default.
    """
    async with infrahub_api(kubeconfig) as url:
        await wait_for_infrahub_branch_ready(url, INFRAHUB_ADMIN_TOKEN)
        original = await seed_infrahub_data(url, INFRAHUB_ADMIN_TOKEN)
        original_probe, outage_probe = str(uuid.uuid4()), str(uuid.uuid4())
        await _wait_for_postgres_marker_write(kubeconfig, original_probe)
        instances = postgres_instances(kubeconfig)
        for instance in instances:
            await wait_for_postgres_markers(kubeconfig, instance, [original_probe])

        primary = await wait_for_postgres(kubeconfig)
        original_pod = json.loads(kubectl(kubeconfig, "get", "pod", primary, "-o", "json"))
        kubectl(kubeconfig, "delete", "pod", primary, "--grace-period=1", "--timeout=180s")
        promoted = await wait_for_postgres(
            kubeconfig, ready_instances=2, previous=primary, healthy=False
        )
        print(f"Stopped the PostgreSQL primary {primary}; CloudNativePG promoted {promoted}")

        # Prefect records the flow run of each branch creation in this database.
        await wait_for_infrahub_branch_ready(url, INFRAHUB_ADMIN_TOKEN)
        await verify_infrahub_data(url, INFRAHUB_ADMIN_TOKEN, original)
        after_failover = await seed_infrahub_data(url, INFRAHUB_ADMIN_TOKEN)
        await verify_infrahub_data(url, INFRAHUB_ADMIN_TOKEN, after_failover)
        await _wait_for_postgres_marker_write(kubeconfig, outage_probe)

        await wait_for_postgres(kubeconfig)
        recovered_pod = json.loads(kubectl(kubeconfig, "get", "pod", primary, "-o", "json"))
        assert recovered_pod["metadata"]["uid"] != original_pod["metadata"]["uid"], (
            f"{primary} was not recreated"
        )
        # The former primary returns as a replica, so it must have replicated the outage marker.
        for instance in postgres_instances(kubeconfig):
            await wait_for_postgres_markers(kubeconfig, instance, [original_probe, outage_probe])
        await wait_for_infrahub_branch_ready(url, INFRAHUB_ADMIN_TOKEN)
        for data in (original, after_failover):
            await verify_infrahub_data(url, INFRAHUB_ADMIN_TOKEN, data)
    print(pod_summary(kubeconfig))


async def _wait_for_stored_object(url: str, content: str, timeout: int = 300) -> str:
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            return await store_infrahub_object(url, INFRAHUB_ADMIN_TOKEN, content)
        except httpx.HTTPError as exc:
            last = repr(exc)
        await asyncio.sleep(5)
    raise AssertionError(f"Infrahub could not store an object: {last}")


async def _wait_for_object(url: str, identifier: str, content: str, timeout: int = 300) -> None:
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            last = await read_infrahub_object(url, INFRAHUB_ADMIN_TOKEN, identifier)
            if last == content:
                return
        except httpx.HTTPError as exc:
            last = repr(exc)
        await asyncio.sleep(5)
    raise AssertionError(f"Infrahub could not read the object {identifier}: {last}")


async def check_api_servers_share_object_storage(kubeconfig: str) -> None:
    """Store an object through one API server and read it through each of them."""
    content = f"helm-ha-shared-{uuid.uuid4()}"
    async with infrahub_api(kubeconfig) as url:
        identifier = await _wait_for_stored_object(url, content)
    selector, expected = SPREAD_PODS["infrahub-server"]
    pods = json.loads(
        kubectl(
            kubeconfig, "get", "pods", "-l", selector,
            "--field-selector=status.phase=Running", "-o", "json",
        )
    )["items"]
    names = [pod["metadata"]["name"] for pod in pods]
    assert len(names) == expected, f"Expected {expected} running API servers, got {names}"
    for name in names:
        async with portforward_pod(kubeconfig, NAMESPACE, name, 8000) as url:
            await _wait_for_object(url, identifier, content, timeout=60)


async def check_object_storage_node_loss_and_recovery(kubeconfig: str) -> None:
    """Remove one MinIO node, then store and read objects through Infrahub while it is absent.

    MinIO has no leader, so scaling the StatefulSet down, which removes the last
    member, removes a node like any other.
    """
    absent = MINIO_MEMBERS[-1]
    async with infrahub_api(kubeconfig) as url:
        original_content = f"helm-ha-before-{uuid.uuid4()}"
        original = await _wait_for_stored_object(url, original_content)
        await _wait_for_object(url, original, original_content)
        try:
            kubectl(kubeconfig, "scale", "statefulset", MINIO_STATEFULSET, "--replicas=2")
            kubectl(kubeconfig, "wait", "--for=delete", f"pod/{absent}", "--timeout=180s")
            await _wait_for_object(url, original, original_content)
            outage_content = f"helm-ha-outage-{uuid.uuid4()}"
            outage = await _wait_for_stored_object(url, outage_content)
            await _wait_for_object(url, outage, outage_content)
            assert not kubectl(
                kubeconfig, "get", "pod", absent, "--ignore-not-found", "-o", "name"
            ).strip(), f"{absent} came back before the checks without it ended"
        finally:
            kubectl(kubeconfig, "scale", "statefulset", MINIO_STATEFULSET, "--replicas=3")
        kubectl(kubeconfig, "rollout", "status", f"statefulset/{MINIO_STATEFULSET}", "--timeout=300s")
        await _wait_for_object(url, original, original_content)
        await _wait_for_object(url, outage, outage_content)
