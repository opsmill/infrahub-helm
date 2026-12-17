import pytest

from tests.helpers.ha_services import (
    POSTGRES_HEALTHY,
    master_ready,
    parse_info,
    postgres_primary,
    valkey_member,
    write_postgres_marker,
)

INFO_REPLICATION = """# Replication\r
role:master\r
connected_slaves:2\r
slave0:ip=cache-valkey-1.cache-valkey-headless.infrahub-ha.svc.cluster.local,port=6379,state=online\r
master_failover_state:no-failover\r
"""


def test_parse_info_reads_fields_and_skips_sections():
    fields = parse_info(INFO_REPLICATION)
    assert fields["role"] == "master"
    assert fields["connected_slaves"] == "2"
    assert fields["slave0"].startswith("ip=cache-valkey-1.")
    assert "# Replication" not in fields


def test_valkey_member_reads_the_announced_host_name():
    host = "cache-valkey-2.cache-valkey-headless.infrahub-ha.svc.cluster.local"
    assert valkey_member(host) == "cache-valkey-2"
    assert valkey_member("cache-valkey-0") == "cache-valkey-0"


@pytest.mark.parametrize(
    "address", ["10.244.1.7", "cache-valkey-3.cache-valkey-headless", "cache-valkey-sentinel-0", ""]
)
def test_valkey_member_rejects_an_address_that_is_not_a_member(address):
    with pytest.raises(ValueError):
        valkey_member(address)


def test_master_needs_the_master_role_and_enough_replicas():
    assert master_ready({"role": "master", "connected_slaves": "2"}, 2)
    assert master_ready({"role": "master", "connected_slaves": "2"}, 1)
    assert not master_ready({"role": "master", "connected_slaves": "1"}, 2)
    assert not master_ready({"role": "slave", "connected_slaves": "0"}, 0)
    assert not master_ready({}, 0)


def _status(**changes):
    status = {
        "currentPrimary": "taskmanagerdb-1",
        "targetPrimary": "taskmanagerdb-1",
        "readyInstances": 3,
        "phase": POSTGRES_HEALTHY,
    }
    return {**status, **changes}


def test_postgres_primary_of_a_healthy_cluster():
    assert postgres_primary(_status(), ready_instances=3) == "taskmanagerdb-1"
    assert postgres_primary(_status(), ready_instances=3, healthy=True) == "taskmanagerdb-1"


def test_postgres_primary_waits_for_the_end_of_a_failover():
    failing_over = _status(targetPrimary="taskmanagerdb-2", readyInstances=2, phase="Failing over")
    assert postgres_primary(failing_over, ready_instances=2, previous="taskmanagerdb-1") is None
    promoted = _status(
        currentPrimary="taskmanagerdb-2",
        targetPrimary="taskmanagerdb-2",
        readyInstances=2,
        phase="Waiting for the instances to become active",
    )
    assert postgres_primary(promoted, ready_instances=2, previous="taskmanagerdb-1") == (
        "taskmanagerdb-2"
    )
    assert postgres_primary(promoted, ready_instances=3) is None
    assert postgres_primary(promoted, ready_instances=2, healthy=True) is None


def test_postgres_primary_rejects_the_previous_primary_and_an_empty_status():
    assert postgres_primary(_status(), ready_instances=3, previous="taskmanagerdb-1") is None
    assert postgres_primary({}, ready_instances=0) is None


def test_postgres_marker_must_be_a_uuid():
    with pytest.raises(ValueError):
        write_postgres_marker("unused", "taskmanagerdb-1", "x'); DROP TABLE helm_ha_probe; --")
