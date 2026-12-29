"""E2E: install the standalone infrahub-sync chart, wait for its bootstrap Job, and check the
Sync API. Then upgrade with a changed `s3.prefix` and `settings.workPool`, which the bootstrap
reads, and check the start check (FR-007b):

- The upgrade also sets a CPU request in `bootstrap.resources` that no node can meet, so the
  new bootstrap Job stays `Pending`. Its name changes (RR-34). The bootstrap record still names
  the previous work pool. While the Job is held, the new Sync API pod must not become Ready, and
  it must log the start check's refusal that names the upgraded work pool.
- A second upgrade sets a small CPU request. The Job gets a new name again, runs and completes.
- The new Sync API pod became Ready at or after the time the bootstrap wrote its record (read
  from the Job's log). The worker has no readiness probe, so its Ready time is when its
  container started. It may precede the record by the few seconds its start check takes.
- The Sync API answers the same way.

After the install and after the upgrades, the test also checks `/api/health`, and that the Sync
API and the worker can write and execute a file in `/var/lib/infrahub-sync-unpack`, where they
install adapter versions: a volume mounted `noexec` there refuses every adapter with compiled
code. It installs the NetBox adapter from the public repository opsmill/infrahub-sync-adapters and
waits until a worker reports it ready.

A last upgrade runs two workers, each with a volume claim of its own. Kubernetes refuses to change
the claim template of a StatefulSet, so the test first checks that refusal, then deletes the worker
StatefulSet and upgrades, as the chart's README describes. Both new workers must be live and hold
the adapter in their own claim, and that install must survive a restart of both.

Without the hold, an image without the start check also passed: the bootstrap finished before
that image's Sync API became ready. The record is compared instead of the Job's
`completionTime`, because the bootstrap writes the record a few seconds before Kubernetes sets
`completionTime`, and a pod can start correctly in between. No assertion counts restarts.
"""

import asyncio
import json
import subprocess
import time
from datetime import datetime

import httpx
import pytest

from tests.e2e.conftest import portforward_service

pytestmark = [pytest.mark.e2e, pytest.mark.k8s, pytest.mark.sync]

UPGRADED_PREFIX = "infrahub-sync-e2e-upgrade"
UPGRADED_WORK_POOL = "infrahub-sync-e2e-upgrade"
WAIT = "10m"
# A CPU request that no node can meet keeps the bootstrap Job's pod `Pending` (the hold), and a
# small one lets it run (the release). `bootstrap.resources` is part of the Job name's hash.
HOLD_CPU = "1000"
RELEASE_CPU = "10m"
HOLD_TIMEOUT_SECONDS = 300
# The worker has no readiness probe: its `Ready` time is when its container starts, and its
# start check reads the record about 2 seconds later (measured on minikube). Its `Ready` time
# may precede the record write by that much.
WORKER_CHECK_SECONDS = 5
# How long `/api/health` may take to report a live worker. A worker that exited before the record
# was written starts again only after its restart back-off, which Kubernetes caps at 300 s.
WORKER_STATUS_SECONDS = 330


def kubectl(release: dict, *args: str) -> str:
    """Run kubectl in the release namespace and return its output."""
    return subprocess.run(
        ["kubectl", "-n", release["namespace"], "--kubeconfig", release["kubeconfig_path"],
         *args],
        capture_output=True, text=True, check=True, timeout=900,
    ).stdout


def bootstrap_jobs(release: dict) -> list[str]:
    """Return the names of the bootstrap Jobs of the release."""
    output = kubectl(
        release, "get", "jobs", "-l", "app.kubernetes.io/component=bootstrap",
        "-o", "jsonpath={.items[*].metadata.name}",
    )
    return sorted(output.split())


def wait_for_job(release: dict, name: str) -> None:
    """Wait until this Job is complete. A Job that does not complete fails the test."""
    kubectl(release, "wait", "--for=condition=complete", f"job/{name}", f"--timeout={WAIT}")


def wait_for_rollout(release: dict) -> None:
    """Wait until the Sync API and the worker run their current pod template.

    `Available` alone is already true for the pods of the previous revision, so the
    rollout status is what shows that the new pods are ready.
    """
    for kind, component in (("deployment", "api"), ("statefulset", "worker")):
        kubectl(
            release, "rollout", "status", f"{kind}/{release['fullname']}-{component}",
            f"--timeout={WAIT}",
        )


def parse_time(value: str) -> datetime:
    """Parse a Kubernetes timestamp such as `2026-11-16T15:39:43Z`."""
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def job_completion_time(release: dict, name: str) -> datetime:
    """Return the `status.completionTime` of a complete Job."""
    return parse_time(
        kubectl(release, "get", "job", name, "-o", "jsonpath={.status.completionTime}")
    )


def record_written(release: dict, job: str) -> tuple[datetime, str]:
    """Return when the bootstrap wrote its record, truncated to the second, and the evidence.

    The bootstrap logs `bootstrap recorded for ...` right after it writes the record, a few
    seconds before Kubernetes sets the Job's `completionTime`. The start check reads the record,
    not the Job status, so a pod can start correctly between the two. The time is truncated to
    the second because a pod condition's `lastTransitionTime` has a resolution of one second.
    When the log holds no such line (an image without the bootstrap record), the time is when
    the bootstrap container finished, which comes after any record it could have written.
    """
    logs = kubectl(release, "logs", f"job/{job}", "-c", "bootstrap", "--timestamps")
    lines = [line for line in logs.splitlines() if "bootstrap recorded for" in line]
    if lines:
        return parse_time(lines[-1][:19] + "Z"), lines[-1]
    finished = kubectl(
        release, "get", "pods", "-l", f"job-name={job}", "-o",
        'jsonpath={.items[*].status.containerStatuses[?(@.name=="bootstrap")]'
        ".state.terminated.finishedAt}",
    ).split()
    assert finished, f"the bootstrap container of {job} has not finished"
    return parse_time(max(finished)), (
        f"no 'bootstrap recorded' line in the log of {job}; its bootstrap container finished "
        f"at {max(finished)}"
    )


def helm_upgrade(release: dict, *sets: str) -> None:
    """Run `helm upgrade --reuse-values` with these `--set` values, without waiting."""
    command = [
        "helm", "upgrade", release["release"], str(release["chart_path"]),
        "-n", release["namespace"], "--kubeconfig", release["kubeconfig_path"],
        "--reuse-values", "--timeout", "15m",
    ]
    for value in sets:
        command += ["--set", value]
    subprocess.run(command, check=True)


async def replacing_job(release: dict, previous: str) -> str:
    """Wait until one bootstrap Job other than `previous` exists, and return its name."""
    deadline = time.monotonic() + 120
    jobs = bootstrap_jobs(release)
    while time.monotonic() < deadline:
        jobs = bootstrap_jobs(release)
        if previous not in jobs:
            break
        await asyncio.sleep(3)
    assert len(jobs) == 1 and jobs[0] != previous, (
        f"after the upgrade the bootstrap Jobs are {jobs}; expected one Job other than "
        f"{previous}"
    )
    return jobs[0]


def upgraded_pods(release: dict, component: str) -> list[dict]:
    """Return the pods of this component that run with the upgraded work pool.

    Pods of the previous revision can still be listed while they stop, so a pod counts only
    when it is not being deleted and its pod template names the upgraded work pool.
    """
    pods = json.loads(kubectl(
        release, "get", "pods", "-l", f"app.kubernetes.io/component={component}", "-o", "json",
    ))["items"]
    return [
        pod for pod in pods
        if not pod["metadata"].get("deletionTimestamp")
        and UPGRADED_WORK_POOL in json.dumps(pod["spec"]["containers"])
    ]


def current_pod(release: dict, component: str) -> dict:
    """Return the one pod of this component that runs with the upgraded work pool."""
    current = upgraded_pods(release, component)
    assert len(current) == 1, (
        f"expected one {component} pod with work pool {UPGRADED_WORK_POOL}, found "
        f"{[pod['metadata']['name'] for pod in current]}"
    )
    return current[0]


def is_ready(pod: dict) -> bool:
    """Whether the pod's `Ready` condition is true."""
    return any(
        condition["type"] == "Ready" and condition["status"] == "True"
        for condition in pod["status"].get("conditions", [])
    )


def ready_since(pod: dict) -> datetime:
    """Return when the pod's `Ready` condition last became true."""
    for condition in pod["status"].get("conditions", []):
        if condition["type"] == "Ready":
            assert condition["status"] == "True", (pod["metadata"]["name"], condition)
            return parse_time(condition["lastTransitionTime"])
    raise AssertionError(f"pod {pod['metadata']['name']} has no Ready condition")


def refusal(release: dict, pod: dict, container: str) -> tuple[str, str] | None:
    """Return when the container's previous run ended and its start check refusal, or None.

    The refusal is the line that names the upgraded work pool as the expected one. Only an
    image with the start check logs it.
    """
    statuses = pod["status"].get("containerStatuses", [])
    status = next((entry for entry in statuses if entry["name"] == container), None)
    previous = (status or {}).get("lastState", {}).get("terminated")
    if not previous:
        return None
    logs = kubectl(release, "logs", pod["metadata"]["name"], "-c", container, "--previous")
    lines = [
        line for line in logs.splitlines()
        if "the bootstrap record names" in line and f"work pool {UPGRADED_WORK_POOL}" in line
    ]
    return (previous["finishedAt"], lines[-1]) if lines else None


def held_job_state(release: dict, job: str) -> str:
    """Return the state of the held Job's pods: `waiting`, `pending` or `scheduled`.

    `waiting`: no pod is marked unschedulable yet, because the Job controller has not created
    the pod or the scheduler has not tried it yet. `pending`: every pod is `Pending` because it
    cannot be scheduled, so the hold applies. `scheduled`: a pod was given a node, so the hold
    did not apply.
    """
    pods = json.loads(
        kubectl(release, "get", "pods", "-l", f"job-name={job}", "-o", "json")
    )["items"]

    def scheduled(pod: dict, status: str) -> bool:
        return any(
            condition["type"] == "PodScheduled" and condition["status"] == status
            for condition in pod["status"].get("conditions", [])
        )

    if any(
        pod["status"].get("phase", "Pending") != "Pending" or scheduled(pod, "True")
        for pod in pods
    ):
        return "scheduled"
    if pods and all(scheduled(pod, "False") for pod in pods):
        return "pending"
    return "waiting"


async def wait_for_refusal(release: dict, held_job: str) -> tuple[str, str]:
    """While the Job is held, wait for the new Sync API pod's refusal; fail if it gets Ready.

    The record names the previous work pool for as long as the Job is held, so a Sync API
    pod that becomes Ready then did not check the record. The Job's pod can be created and
    marked unschedulable a moment after the Job exists, so the hold is confirmed before the
    refusal is returned, and a scheduled pod fails the test at once.
    """
    deadline = time.monotonic() + HOLD_TIMEOUT_SECONDS
    found = None
    state = "waiting"
    while time.monotonic() < deadline:
        state = held_job_state(release, held_job)
        assert state != "scheduled", (
            f"a pod of the held bootstrap Job {held_job} was scheduled, so the hold did not apply"
        )
        for pod in upgraded_pods(release, "api"):
            assert not is_ready(pod), (
                f"the Sync API pod {pod['metadata']['name']} became Ready while the bootstrap "
                f"Job {held_job} was held and the record named the previous work pool"
            )
            found = found or refusal(release, pod, "api")
        if found and state == "pending":
            return found
        await asyncio.sleep(3)
    if found:
        raise AssertionError(
            f"the held bootstrap Job {held_job} had no unschedulable pod within "
            f"{HOLD_TIMEOUT_SECONDS} s (last state: {state}), so the hold did not apply"
        )
    raise AssertionError(
        f"no Sync API pod with work pool {UPGRADED_WORK_POOL} logged the start check's refusal "
        f"within {HOLD_TIMEOUT_SECONDS} s while the bootstrap Job {held_job} was held"
    )


def live_worker_names(health: httpx.Response, since: datetime | None) -> set[str]:
    """Return the live workers of a health report, only those with a heartbeat after `since`.

    Each worker process registers under a new random name, and a replaced worker counts as live
    until its last heartbeat is 30 seconds old.
    """
    if health.status_code != 200:
        return set()
    return {
        worker["name"]
        for worker in health.json()["workers"]["items"]
        if worker["state"] == "live"
        and (since is None or parse_time(worker["last_heartbeat"]) > since)
    }


async def check_sync_api(
    release: dict, workers: int = 1, since: datetime | None = None
) -> None:
    """Check `/api/version`, `/api/me` with the API token, and `/api/health` with live workers.

    `since` counts only the workers that sent a heartbeat after that time.
    """
    async with portforward_service(
        release["kubeconfig_path"], release["namespace"], 8000,
        name=f"{release['fullname']}-api", ready_path="/api/version",
    ) as url, httpx.AsyncClient(base_url=url, timeout=10) as client:
        version = (await client.get("/api/version")).raise_for_status().json()
        assert version["server_version"], version

        denied = await client.get("/api/me")
        assert denied.status_code in (401, 403), denied.text
        principal = (
            await client.get("/api/me", headers={"Authorization": f"Bearer {release['token']}"})
        ).raise_for_status().json()
        assert principal["actor"] == "admin", principal
        assert principal["administrator"] is True, principal

        # `/api/health` (which replaced `/api/status` in 3.0.0a8) reads every component and the
        # work pool. It answers 503 while a component is down or fewer than
        # `settings.healthMinWorkers` workers are live. The worker reports its heartbeat a few
        # seconds after it starts. A worker that exited just before the bootstrap wrote its record
        # starts again only after its restart back-off, which Kubernetes caps at 300 s, so the
        # wait is longer than that cap.
        deadline = time.monotonic() + WORKER_STATUS_SECONDS
        health = await client.get("/api/health")
        while time.monotonic() < deadline and len(live_worker_names(health, since)) < workers:
            await asyncio.sleep(5)
            health = await client.get("/api/health")
        assert health.status_code == 200, health.text
        report = health.json()
        assert report["status"] == "healthy", report
        assert len(live_worker_names(health, since)) >= workers, report


ADAPTER_DIRECTORY = "/var/lib/infrahub-sync-unpack"
# Writes a script into the adapter directory and runs it: it fails with `PermissionError` when
# the directory is not writable by the Sync user, and when the volume is mounted `noexec`.
EXEC_CHECK = (
    "import os, subprocess, sys, tempfile\n"
    f"directory = {ADAPTER_DIRECTORY!r}\n"
    "fd, path = tempfile.mkstemp(dir=directory, suffix='.sh')\n"
    "os.write(fd, b'#!/bin/sh\\necho exec-ok\\n'); os.close(fd); os.chmod(path, 0o700)\n"
    "try:\n"
    "    print(subprocess.run([path], capture_output=True, text=True, check=True).stdout.strip())\n"
    "finally:\n"
    "    os.unlink(path)\n"
)


def live_pods(release: dict, component: str) -> list[dict]:
    """Return the running pods of this component that are not being deleted, by name."""
    pods = [
        pod for pod in json.loads(kubectl(
            release, "get", "pods", "-l", f"app.kubernetes.io/component={component}", "-o",
            "json",
        ))["items"]
        if not pod["metadata"].get("deletionTimestamp") and pod["status"]["phase"] == "Running"
    ]
    return sorted(pods, key=lambda pod: pod["metadata"]["name"])


def live_pod(release: dict, component: str) -> dict:
    """Return the one running pod of this component that is not being deleted."""
    pods = live_pods(release, component)
    assert len(pods) == 1, [pod["metadata"]["name"] for pod in pods]
    return pods[0]


def run_python(release: dict, pod: str, container: str, code: str) -> str:
    """Run Python code in a container and return its output."""
    return kubectl(
        release, "exec", pod, "-c", container, "--", "python", "-I", "-c", code
    ).strip()


def check_adapter_directories(release: dict) -> None:
    """Check that the Sync API and each worker can write and execute in the adapter directory."""
    for component in ("api", "worker"):
        for pod in live_pods(release, component):
            output = run_python(release, pod["metadata"]["name"], component, EXEC_CHECK)
            assert output == "exec-ok", (pod["metadata"]["name"], output)
    worker = live_pods(release, "worker")[0]
    env = {
        entry["name"]: entry.get("value")
        for container in worker["spec"]["containers"]
        for entry in container.get("env", [])
    }
    assert env.get("INFRAHUB_SYNC_ADAPTER_UNPACK_DIR") == ADAPTER_DIRECTORY, env


# A maintained adapter in the public repository opsmill/infrahub-sync-adapters. Its install reads
# the repository with git, and the metadata of its locked wheels from the public package index.
ADAPTER_SOURCE = "opsmill"
ADAPTER_SOURCE_ADDRESS = "https://github.com/opsmill/infrahub-sync-adapters"
ADAPTER = "netbox"
ADAPTER_REFERENCE = "netbox/v1.1.0"
ADAPTER_PROJECT = "adapters/netbox"
# A worker records its installed versions after each install pass and every 60 seconds.
ADAPTER_READY_SECONDS = 300


async def install_adapter(release: dict) -> dict:
    """Record the adapter source, install the adapter from it, and return the installed adapter."""
    headers = {"Authorization": f"Bearer {release['token']}"}
    async with portforward_service(
        release["kubeconfig_path"], release["namespace"], 8000,
        name=f"{release['fullname']}-api", ready_path="/api/version",
    ) as url, httpx.AsyncClient(base_url=url, timeout=660, headers=headers) as client:
        source = await client.post(
            "/api/adapter-sources",
            headers={"Idempotency-Key": "e2e-adapter-source"},
            json={"name": ADAPTER_SOURCE, "address": ADAPTER_SOURCE_ADDRESS},
        )
        assert source.status_code in (200, 201), source.text
        install = await client.post(
            "/api/adapters/install/adapter-source",
            headers={"Idempotency-Key": "e2e-adapter-install"},
            json={
                "adapter_source": ADAPTER_SOURCE,
                "reference": ADAPTER_REFERENCE,
                "directory": ADAPTER_PROJECT,
                "reason": "infrahub-helm end-to-end test",
                "check": False,
            },
        )
        assert install.status_code in (200, 201), install.text
        answer = install.json()
        assert answer["adapter"]["name"] == ADAPTER, answer
        print(f"installed {ADAPTER_REFERENCE}: HTTP {install.status_code}, {answer['adapter']}")
        return answer["adapter"]


async def wait_for_adapter_ready(release: dict, version: str) -> None:
    """Wait until a worker reports the adapter version installed in its adapter directory."""
    headers = {"Authorization": f"Bearer {release['token']}"}
    async with portforward_service(
        release["kubeconfig_path"], release["namespace"], 8000,
        name=f"{release['fullname']}-api", ready_path="/api/version",
    ) as url, httpx.AsyncClient(base_url=url, timeout=10, headers=headers) as client:
        deadline = time.monotonic() + ADAPTER_READY_SECONDS
        adapters = {}
        while time.monotonic() < deadline:
            adapters = (await client.get("/api/health")).json()["adapters"]
            ready = {(entry["name"], entry["version"]): entry["workers"]
                     for entry in adapters.get("ready", [])}
            if ready.get((ADAPTER, version), 0) >= 1:
                assert not adapters.get("preheat_errors"), adapters
                print(f"{ADAPTER} {version} ready on {ready[(ADAPTER, version)]} worker(s)")
                return
            await asyncio.sleep(10)
        raise AssertionError(f"no worker reports {ADAPTER} {version} ready: {adapters}")


def wait_for_installed_adapter(release: dict, sha256: str) -> dict[str, str]:
    """Wait until each worker pod holds the adapter version, and return when each installed it.

    `/api/health` also counts the workers that were replaced, so this reads the pods themselves.
    A worker writes the manifest last, so its modification time is the time of the install.
    """
    code = (
        "import pathlib\n"
        f"found = list(pathlib.Path({ADAPTER_DIRECTORY!r}).rglob({sha256 + '.manifest.json'!r}))\n"
        f"found = [m for m in found if m.with_name({sha256!r}).is_dir()]\n"
        "print(found[0].stat().st_mtime_ns if found else '')"
    )
    deadline = time.monotonic() + ADAPTER_READY_SECONDS
    installed = {}
    while time.monotonic() < deadline:
        installed = {
            pod["metadata"]["name"]: run_python(release, pod["metadata"]["name"], "worker", code)
            for pod in live_pods(release, "worker")
        }
        if installed and all(installed.values()):
            return installed
        time.sleep(5)
    raise AssertionError(f"a worker pod does not hold {ADAPTER} {sha256}: {installed}")


def restart_workers(release: dict) -> None:
    """Delete the worker pods and wait until a new pod runs under each of their names."""
    previous = {pod["metadata"]["name"]: pod["metadata"]["uid"]
                for pod in live_pods(release, "worker")}
    kubectl(release, "delete", "pod", *previous, "--wait=true")
    deadline = time.monotonic() + 300
    current = {}
    while time.monotonic() < deadline:
        current = {pod["metadata"]["name"]: pod["metadata"]["uid"]
                   for pod in live_pods(release, "worker")}
        if set(current) == set(previous) and not set(current.values()) & set(previous.values()):
            return
        time.sleep(3)
    raise AssertionError(f"the worker pods {previous} were not replaced: {current}")


def adapter_volume(pod: dict) -> dict:
    """Return the `adapter-unpack` volume of a worker pod."""
    return next(v for v in pod["spec"]["volumes"] if v["name"] == "adapter-unpack")


async def test_sync_installs_and_upgrades(infrahub_sync_k8s):
    release = infrahub_sync_k8s

    # Install: one bootstrap Job, which completes.
    jobs = bootstrap_jobs(release)
    assert len(jobs) == 1, jobs
    first_job = jobs[0]
    wait_for_job(release, first_job)
    await check_sync_api(release)
    check_adapter_directories(release)
    assert "emptyDir" in adapter_volume(live_pod(release, "worker"))
    # An adapter install from Git, and the worker's install of that version into its directory.
    adapter = await install_adapter(release)
    await wait_for_adapter_ready(release, adapter["version"])

    # Upgrade with settings the bootstrap reads: the Job gets a new name (RR-34). The work pool
    # is part of the bootstrap record, so the record no longer matches the new pods (FR-007b).
    # The Job is held, so the new pods start while the record names the previous work pool.
    helm_upgrade(
        release,
        f"s3.prefix={UPGRADED_PREFIX}",
        f"settings.workPool={UPGRADED_WORK_POOL}",
        f"bootstrap.resources.requests.cpu={HOLD_CPU}",
    )
    held_job = await replacing_job(release, first_job)
    refused_at, refused_line = await wait_for_refusal(release, held_job)
    print(f"held Job {held_job}; Sync API refused run ended at {refused_at}: {refused_line}")

    # Release the hold: the Job gets a new name again, runs and writes the record.
    helm_upgrade(release, f"bootstrap.resources.requests.cpu={RELEASE_CPU}")
    new_job = await replacing_job(release, held_job)
    wait_for_job(release, new_job)
    wait_for_rollout(release)

    # The new pods became ready only after the new Job wrote the bootstrap record. The exact
    # number of restarts is not checked.
    completed = job_completion_time(release, new_job)
    written, evidence = record_written(release, new_job)
    for component, allowance in (("api", 0), ("worker", WORKER_CHECK_SECONDS)):
        pod = current_pod(release, component)
        ready = ready_since(pod)
        restarts = [entry["restartCount"] for entry in pod["status"]["containerStatuses"]]
        timeline = (
            f"{component} pod {pod['metadata']['name']} (restarts {restarts}) Ready at "
            f"{ready.isoformat()}; record written at {written.isoformat()} ({evidence}); "
            f"Job {new_job} completed at {completed.isoformat()}"
        )
        print(timeline)
        assert (ready - written).total_seconds() >= -allowance, (
            f"the pod became Ready before the bootstrap record: {timeline}"
        )

    await check_sync_api(release)

    # Two workers, each with a volume claim of its own. Kubernetes refuses to add a claim template
    # to a StatefulSet, so the documented procedure deletes the StatefulSet before the upgrade.
    # The bootstrap reads none of the worker values, so no new Job runs.
    changes = ("worker.adapters.persistence.enabled=true", "worker.replicaCount=2")
    with pytest.raises(subprocess.CalledProcessError):
        helm_upgrade(release, *changes)
    worker = f"{release['fullname']}-worker"
    kubectl(release, "delete", "statefulset", worker, "--wait=true")
    helm_upgrade(release, *changes)
    wait_for_rollout(release)
    assert bootstrap_jobs(release) == [new_job]
    workers = live_pods(release, "worker")
    assert {pod["metadata"]["name"]: adapter_volume(pod) for pod in workers} == {
        name: {
            "name": "adapter-unpack",
            "persistentVolumeClaim": {"claimName": f"adapter-unpack-{name}"},
        }
        for name in (f"{worker}-0", f"{worker}-1")
    }
    check_adapter_directories(release)
    started = max(
        parse_time(status["state"]["running"]["startedAt"])
        for pod in workers for status in pod["status"]["containerStatuses"]
    )
    await check_sync_api(release, workers=2, since=started)
    # Each worker installs the active version into its own claim, and finds that same install, not
    # a new one, after a restart of both workers. So does a file that names the pod.
    installed = wait_for_installed_adapter(release, adapter["sha256"])
    assert len(installed) == 2, installed
    marker = f"{ADAPTER_DIRECTORY}/e2e-persistence-marker"
    for name in installed:
        run_python(release, name, "worker", f"open({marker!r}, 'x').write({name!r})")
    restart_workers(release)
    for name in installed:
        kept = run_python(release, name, "worker", f"print(open({marker!r}).read())")
        assert kept == name, (name, kept)
    assert wait_for_installed_adapter(release, adapter["sha256"]) == installed
    print(f"both workers kept their install of {ADAPTER} across a restart: {installed}")
