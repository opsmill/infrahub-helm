import subprocess

import pytest

from tests.helpers.vcluster import NODE_NOT_JOINED, SUBNET_TAKEN, create_vcluster

CREATE = ["vcluster", "create", "pytest-test"]
DELETE = ["vcluster", "delete", "pytest-test"]
TAKEN = (
    "failed to create network vcluster.pytest-test with subnet 172.19.0.0/16: "
    f"Error response from daemon: invalid pool request: {SUBNET_TAKEN}"
)


class FakeRun:
    """Answer each `vcluster create` with the next result; record every call."""

    def __init__(self, create_results: list[tuple[int, str]]) -> None:
        self.create_results = list(create_results)
        self.calls: list[list[str]] = []

    def __call__(self, cmd, **_kwargs) -> subprocess.CompletedProcess[str]:
        self.calls.append(cmd)
        if cmd == CREATE:
            returncode, stderr = self.create_results.pop(0)
            return subprocess.CompletedProcess(cmd, returncode, "", stderr)
        return subprocess.CompletedProcess(cmd, 0, "", "")


def test_creates_once_when_the_first_attempt_succeeds():
    run = FakeRun([(0, "")])
    create_vcluster(CREATE, DELETE, run=run, sleep=lambda _: None)
    assert run.calls == [CREATE]


NOT_JOINED = f"fatal failed to start vCluster standalone. {NODE_NOT_JOINED}: signal: killed:"


@pytest.mark.parametrize("error", [TAKEN, NOT_JOINED], ids=["subnet-taken", "node-not-joined"])
def test_deletes_and_creates_again_after_a_runner_error(error):
    run = FakeRun([(1, error), (0, "")])
    delays: list[float] = []
    create_vcluster(CREATE, DELETE, delay=10, run=run, sleep=delays.append)
    assert run.calls == [CREATE, DELETE, CREATE]
    assert delays == [10]


def test_raises_when_the_subnet_stays_taken():
    run = FakeRun([(1, TAKEN)] * 3)
    with pytest.raises(subprocess.CalledProcessError) as error:
        create_vcluster(CREATE, DELETE, attempts=3, run=run, sleep=lambda _: None)
    assert run.calls == [CREATE, DELETE, CREATE, DELETE, CREATE]
    assert SUBNET_TAKEN in error.value.stderr


def test_raises_at_once_on_any_other_error():
    run = FakeRun([(1, "fatal: the Docker daemon is not running")])
    with pytest.raises(subprocess.CalledProcessError):
        create_vcluster(CREATE, DELETE, run=run, sleep=lambda _: None)
    assert run.calls == [CREATE]
