import subprocess
from dataclasses import dataclass, field

import pytest

from tests.helpers import vcluster
from tests.helpers.vcluster import NETWORK_CREATE_ATTEMPTS, create_vcluster

NETWORK = "vcluster.pytest-test"
CREATE_CMD = ["vcluster", "create", "pytest-test"]


@dataclass
class FakeDocker:
    """Run `docker network` and `vcluster create` commands in memory.

    Each temporary network gets a new subnet. The first `taken_subnets` creations
    with an explicit subnet fail, as when another job has taken the subnet.
    """

    taken_subnets: int = 0
    daemon_running: bool = True
    vcluster_works: bool = True
    probes: int = 0
    networks: dict[str, str] = field(default_factory=dict)
    commands: list[list[str]] = field(default_factory=list)
    requested_subnets: list[str] = field(default_factory=list)
    networks_seen_by_vcluster: list[dict[str, str]] = field(default_factory=list)

    def run(self, cmd, *, check, **_kwargs) -> subprocess.CompletedProcess[str]:
        returncode, stdout = self._execute(list(cmd))
        if check and returncode:
            raise subprocess.CalledProcessError(returncode, cmd)
        return subprocess.CompletedProcess(cmd, returncode, stdout)

    def _execute(self, cmd: list[str]) -> tuple[int, str]:
        self.commands.append(cmd)
        if cmd == CREATE_CMD:
            self.networks_seen_by_vcluster.append(dict(self.networks))
            return (0 if self.vcluster_works else 1), ""
        if not self.daemon_running:
            return 1, ""
        match cmd:
            case ["docker", "network", "create", "--subnet", subnet, name]:
                self.requested_subnets.append(subnet)
                if len(self.requested_subnets) <= self.taken_subnets:
                    return 1, ""
                self.networks[name] = subnet
            case ["docker", "network", "create", name]:
                self.probes += 1
                self.networks[name] = f"172.{self.probes}.0.0/16"
            case ["docker", "network", "inspect", "--format", _, name]:
                return 0, f"{self.networks[name]}\n"
            case ["docker", "network", "rm", name]:
                del self.networks[name]
            case _:
                pytest.fail(f"unexpected command: {cmd}")
        return 0, ""


@pytest.fixture
def install(monkeypatch):
    def _install(docker: FakeDocker) -> FakeDocker:
        monkeypatch.setattr(vcluster.subprocess, "run", docker.run)
        monkeypatch.setattr(vcluster.time, "sleep", lambda _: None)
        return docker

    return _install


def test_creates_the_network_before_the_vcluster(install):
    docker = install(FakeDocker())

    create_vcluster(CREATE_CMD, "pytest-test")

    assert docker.networks_seen_by_vcluster == [{NETWORK: "172.1.0.0/16"}]


def test_uses_another_subnet_when_the_first_ones_are_taken(install):
    docker = install(FakeDocker(taken_subnets=2))

    create_vcluster(CREATE_CMD, "pytest-test")

    assert docker.requested_subnets == ["172.1.0.0/16", "172.2.0.0/16", "172.3.0.0/16"]
    assert docker.networks_seen_by_vcluster == [{NETWORK: "172.3.0.0/16"}]


def test_stops_after_the_last_attempt(install):
    docker = install(FakeDocker(taken_subnets=NETWORK_CREATE_ATTEMPTS))

    with pytest.raises(subprocess.CalledProcessError):
        create_vcluster(CREATE_CMD, "pytest-test")

    assert len(docker.requested_subnets) == NETWORK_CREATE_ATTEMPTS
    assert docker.networks_seen_by_vcluster == []
    assert docker.networks == {}


def test_does_not_retry_when_docker_cannot_create_any_network(install):
    docker = install(FakeDocker(daemon_running=False))

    with pytest.raises(subprocess.CalledProcessError):
        create_vcluster(CREATE_CMD, "pytest-test")

    assert len(docker.commands) == 1


def test_removes_the_network_when_the_vcluster_is_not_created(install):
    docker = install(FakeDocker(vcluster_works=False))

    with pytest.raises(subprocess.CalledProcessError) as error:
        create_vcluster(CREATE_CMD, "pytest-test")

    assert error.value.cmd == CREATE_CMD
    assert len(docker.networks_seen_by_vcluster) == 1
    assert docker.networks == {}
