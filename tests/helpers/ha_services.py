"""The Valkey, PostgreSQL and MinIO services of the HA test deployment, and the
observations that the failover checks make on them.

The test installs PostgreSQL and MinIO the way the high availability guide of
the Infrahub documentation does: the same charts, chart versions and values.
Where the guide installs Redis with Sentinel from the Bitnami chart, the test
installs Valkey with Sentinel from the chart that the `infrahub` chart pins.
"""

import asyncio
import json
import subprocess
import time
import uuid
from pathlib import Path
from typing import NamedTuple

from tests.helpers.ha import NAMESPACE, RETRYABLE_ERRORS, command_error, kubectl


class ChartSource(NamedTuple):
    """A chart that `helm upgrade --install` takes as is: a path, an OCI reference, or a name in `repo`."""

    chart: str
    version: str | None = None
    repo: str | None = None


# The charts and versions that the high availability guide installs.
MINIO_CHART = ChartSource("oci://registry-1.docker.io/bitnamicharts/minio", "15.0.5")
CNPG_CHART = ChartSource("cloudnative-pg", "0.23.2", "https://cloudnative-pg.github.io/charts")

# The release names of the guide, which the URLs in infrahub-ha-values.yaml depend on.
VALKEY_RELEASE = "cache"
MINIO_RELEASE = "objectstore"
CNPG_RELEASE = "cnpg"

VALKEY_STATEFULSET = "cache-valkey"
VALKEY_MEMBERS = tuple(f"{VALKEY_STATEFULSET}-{index}" for index in range(3))
SENTINELS = tuple(f"{VALKEY_STATEFULSET}-sentinel-{index}" for index in range(3))
VALKEY_MASTER_SET = "mymaster"
SENTINEL_PORT = "26379"
# The chart turns off the default user of Sentinel, so clients log in as this user.
SENTINEL_USER = "sentinel"
# Also written in valkey-ha-values.yaml and in the Sentinel URLs of infrahub-ha-values.yaml.
SENTINEL_PASSWORD = "infrahub-ha-sentinel"

POSTGRES_CLUSTER = "taskmanagerdb"
POSTGRES_INSTANCES = 3
POSTGRES_HEALTHY = "Cluster in healthy state"

MINIO_STATEFULSET = "objectstore-minio"
MINIO_MEMBERS = tuple(f"{MINIO_STATEFULSET}-{index}" for index in range(3))

# Every pod that must keep running through a failover of a supporting service.
INFRAHUB_PODS = (
    "service=infrahub-server",
    "service=infrahub-task-worker",
    "infrahub/service=task-manager",
    "infrahub/service=task-manager-background-svc",
)


class SpreadPods(NamedTuple):
    """Pods that the guide requires on distinct nodes."""

    selector: str
    count: int


SPREAD_PODS = {
    "infrahub-server": SpreadPods("service=infrahub-server", 3),
    "task-worker": SpreadPods("service=infrahub-task-worker", 3),
    "task-manager": SpreadPods("infrahub/service=task-manager", 3),
    "valkey": SpreadPods(
        f"app.kubernetes.io/instance={VALKEY_RELEASE},app.kubernetes.io/component=valkey", 3
    ),
    "sentinel": SpreadPods(
        f"app.kubernetes.io/instance={VALKEY_RELEASE},app.kubernetes.io/component=sentinel", 3
    ),
    # The provisioning Job of the chart has the same instance label.
    "minio": SpreadPods(
        f"app.kubernetes.io/instance={MINIO_RELEASE},"
        "app.kubernetes.io/component!=minio-provisioning",
        3,
    ),
}
POSTGRES_PODS = f"cnpg.io/cluster={POSTGRES_CLUSTER},cnpg.io/podRole=instance"

# Lets a wait loop retry a command that hangs on a pod that is stopping or starting.
EXEC_TIMEOUT = 60


def helm_release(
    kubeconfig: str, release: str, source: ChartSource, values_files: tuple[Path, ...] = ()
) -> None:
    """Install a release without waiting for its pods, so that the releases start together.

    Helm still waits for the Jobs of the chart's hooks.
    """
    command = ["helm", "upgrade", "--install", release, source.chart]
    if source.version:
        command += ["--version", source.version]
    if source.repo:
        command += ["--repo", source.repo]
    command += ["-n", NAMESPACE, "--kubeconfig", kubeconfig]
    for values_file in values_files:
        command += ["-f", str(values_file)]
    subprocess.run([*command, "--timeout", "15m"], check=True)


async def apply_when_admitted(kubeconfig: str, manifest: Path, timeout: int = 180) -> None:
    """Apply a manifest whose admission webhook can still be starting after its Deployment is ready."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            kubectl(kubeconfig, "apply", "-f", str(manifest))
            return
        except RETRYABLE_ERRORS as exc:
            if time.monotonic() > deadline:
                raise AssertionError(
                    f"Could not apply {manifest.name}: {command_error(exc)}"
                ) from exc
        await asyncio.sleep(5)


def pod_nodes(kubeconfig: str, selector: str) -> list[str]:
    pods = json.loads(kubectl(kubeconfig, "get", "pods", "-l", selector, "-o", "json"))
    return [pod["spec"]["nodeName"] for pod in pods["items"]]


def pod_restarts(kubeconfig: str, selectors: tuple[str, ...] = INFRAHUB_PODS) -> dict:
    """Map each pod to its UID and its container restarts, which change when it restarts."""
    restarts = {}
    for selector in selectors:
        pods = json.loads(kubectl(kubeconfig, "get", "pods", "-l", selector, "-o", "json"))
        for pod in pods["items"]:
            statuses = pod["status"].get("containerStatuses", [])
            restarts[pod["metadata"]["name"]] = (
                pod["metadata"]["uid"],
                sum(status.get("restartCount", 0) for status in statuses),
            )
    return restarts


async def _poll(probe, *, timeout: int, describe: str):
    """Call `probe` every 5 seconds until it returns a value other than None.

    An unexpected reply from a pod that is stopping or starting is retried like a failed command.
    """
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            result, last = probe()
            if result is not None:
                return result
        except RETRYABLE_ERRORS as exc:
            last = command_error(exc)
        except (AssertionError, ValueError) as exc:
            last = str(exc)
        await asyncio.sleep(5)
    raise AssertionError(f"{describe} after {timeout} seconds: {last}")


# ---------------------------------------------------------------------------
# Valkey with Sentinel
# ---------------------------------------------------------------------------
def valkey_cli(kubeconfig: str, member: str, *args: str) -> str:
    return kubectl(
        kubeconfig, "exec", member, "-c", "valkey", "--", "valkey-cli", *args, timeout=EXEC_TIMEOUT
    )


def parse_info(output: str) -> dict[str, str]:
    """Read the `field:value` lines of an INFO reply."""
    fields = {}
    for line in output.splitlines():
        field, separator, value = line.strip().partition(":")
        if separator and not field.startswith("#"):
            fields[field] = value
    return fields


def valkey_member(address: str) -> str:
    """Name the member behind a host name that Sentinel announces.

    The chart announces host names such as
    cache-valkey-1.cache-valkey-headless.infrahub-ha.svc.cluster.local.
    """
    member = address.split(".", 1)[0]
    if member not in VALKEY_MEMBERS:
        raise ValueError(f"Address does not identify a Valkey member: {address!r}")
    return member


def master_ready(replication: dict[str, str], replicas: int) -> bool:
    """Tell whether a member is the master and has at least `replicas` connected replicas."""
    return (
        replication.get("role") == "master"
        and int(replication.get("connected_slaves", "0")) >= replicas
    )


def sentinel_master(kubeconfig: str, sentinel: str) -> str:
    """Ask one Sentinel which member is the master."""
    output = kubectl(
        kubeconfig, "exec", sentinel, "-c", "sentinel", "--",
        # The password goes through the environment, which valkey-cli reads without a warning.
        "env", f"REDISCLI_AUTH={SENTINEL_PASSWORD}",
        "valkey-cli", "--user", SENTINEL_USER, "-p", SENTINEL_PORT,
        "SENTINEL", "get-master-addr-by-name", VALKEY_MASTER_SET,
        timeout=EXEC_TIMEOUT,
    )
    address = output.split()
    assert len(address) == 2, f"Unexpected reply from {sentinel}: {output!r}"
    return valkey_member(address[0])


def valkey_replication(kubeconfig: str, member: str) -> dict[str, str]:
    return parse_info(valkey_cli(kubeconfig, member, "INFO", "replication"))


async def wait_for_valkey_master(
    kubeconfig: str, *, replicas: int = 2, previous: str | None = None, timeout: int = 300
) -> str:
    """Wait until the Sentinels agree on a master other than `previous` with `replicas` replicas or more."""

    def probe():
        masters = {sentinel_master(kubeconfig, sentinel) for sentinel in SENTINELS}
        if len(masters) != 1:
            return None, f"the Sentinels name different masters: {masters}"
        master = masters.pop()
        replication = valkey_replication(kubeconfig, master)
        if master != previous and master_ready(replication, replicas):
            return master, None
        return None, f"{master}: {replication}"

    return await _poll(
        probe,
        timeout=timeout,
        describe=f"No Valkey master other than {previous} with {replicas} replicas",
    )


async def wait_for_valkey_replica(
    kubeconfig: str, member: str, master: str, timeout: int = 300
) -> None:
    def probe():
        replication = valkey_replication(kubeconfig, member)
        if (
            replication.get("role") == "slave"
            and valkey_member(replication.get("master_host", "")) == master
            and replication.get("master_link_status") == "up"
        ):
            return True, None
        return None, replication

    await _poll(probe, timeout=timeout, describe=f"{member} is not a replica of {master}")


# ---------------------------------------------------------------------------
# PostgreSQL cluster of CloudNativePG
# ---------------------------------------------------------------------------
def postgres_status(kubeconfig: str) -> dict:
    cluster = json.loads(
        kubectl(kubeconfig, "get", "clusters.postgresql.cnpg.io", POSTGRES_CLUSTER, "-o", "json")
    )
    return cluster.get("status", {})


def postgres_primary(
    status: dict, *, ready_instances: int, previous: str | None = None, healthy: bool = False
) -> str | None:
    """Return the primary once the operator has promoted it, unless it is `previous`.

    CloudNativePG sets `targetPrimary` when it starts a failover and
    `currentPrimary` when the new primary runs, so they differ in between.
    """
    primary = status.get("currentPrimary")
    if not primary or primary != status.get("targetPrimary") or primary == previous:
        return None
    if status.get("readyInstances", 0) < ready_instances:
        return None
    if healthy and status.get("phase") != POSTGRES_HEALTHY:
        return None
    return primary


async def wait_for_postgres(
    kubeconfig: str,
    *,
    ready_instances: int = POSTGRES_INSTANCES,
    previous: str | None = None,
    healthy: bool = True,
    timeout: int = 600,
) -> str:
    def probe():
        status = postgres_status(kubeconfig)
        primary = postgres_primary(
            status, ready_instances=ready_instances, previous=previous, healthy=healthy
        )
        return primary, {
            key: status.get(key)
            for key in ("phase", "currentPrimary", "targetPrimary", "readyInstances")
        }

    return await _poll(
        probe,
        timeout=timeout,
        describe=f"No PostgreSQL primary other than {previous} with {ready_instances} ready instances",
    )


def psql(kubeconfig: str, instance: str, sql: str) -> str:
    """Run SQL on one instance as the database superuser, in the `postgres` database.

    The markers stay out of the database of Prefect.
    """
    return kubectl(
        kubeconfig, "exec", instance, "-c", "postgres", "--",
        "psql", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-tAc", sql,
        timeout=EXEC_TIMEOUT,
    )


def _marker_literals(markers: list[str]) -> str:
    # Only internally generated UUIDs enter the SQL literal.
    return ", ".join(f"'{uuid.UUID(marker)}'" for marker in markers)


def write_postgres_marker(kubeconfig: str, primary: str, marker: str) -> None:
    psql(
        kubeconfig,
        primary,
        "CREATE TABLE IF NOT EXISTS helm_ha_probe (id uuid PRIMARY KEY); "
        f"INSERT INTO helm_ha_probe VALUES ({_marker_literals([marker])}) ON CONFLICT DO NOTHING",
    )


async def wait_for_postgres_markers(
    kubeconfig: str, instance: str, markers: list[str], timeout: int = 180
) -> None:
    """Read the markers on one instance, so a replica proves that it replicated them."""

    def probe():
        output = psql(
            kubeconfig,
            instance,
            f"SELECT count(*) FROM helm_ha_probe WHERE id IN ({_marker_literals(markers)})",
        ).strip()
        return (True if output == str(len(markers)) else None), output

    await _poll(probe, timeout=timeout, describe=f"{instance} does not hold the markers")


def postgres_instances(kubeconfig: str) -> list[str]:
    return sorted(postgres_status(kubeconfig).get("instanceNames", []))
