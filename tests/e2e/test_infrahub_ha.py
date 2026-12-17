"""The stack of the high availability guide: placement of every replicated
service, shared object storage, and the loss and recovery of the Neo4j writer,
the Valkey master, the PostgreSQL primary and a MinIO node.

Each failover test ends once the stack has recovered, so the next one starts
from a healthy deployment.
"""

import pytest

from tests.e2e.ha_checks import (
    check_api_servers_share_object_storage,
    check_object_storage_node_loss_and_recovery,
    check_postgresql_primary_loss_and_recovery,
    check_valkey_master_loss_and_recovery,
    check_writer_loss_and_recovery,
)
from tests.helpers.ha_services import (
    POSTGRES_INSTANCES,
    POSTGRES_PODS,
    SPREAD_PODS,
    pod_nodes,
)

pytestmark = [pytest.mark.e2e, pytest.mark.k8s, pytest.mark.ha]


async def test_neo4j_members_run_on_distinct_nodes(infrahub_ha_k8s):
    nodes = pod_nodes(infrahub_ha_k8s, "app=infrahub-ha")
    assert len(nodes) == 3, f"Expected three Neo4j members, got {len(nodes)}"
    assert len(set(nodes)) == 3, f"Neo4j members must occupy distinct nodes: {nodes}"


@pytest.mark.parametrize("service", SPREAD_PODS)
async def test_replicated_services_run_on_distinct_nodes(infrahub_ha_k8s, service):
    selector, expected = SPREAD_PODS[service]
    nodes = pod_nodes(infrahub_ha_k8s, selector)
    assert len(nodes) == expected, f"Expected {expected} pods for {selector}, got {len(nodes)}"
    assert len(set(nodes)) == expected, f"The pods of {selector} must occupy distinct nodes: {nodes}"


async def test_postgresql_runs_three_instances(infrahub_ha_k8s):
    # The guide keeps the preferred, not required, anti-affinity of CloudNativePG,
    # so the instances may share a node.
    nodes = pod_nodes(infrahub_ha_k8s, POSTGRES_PODS)
    print(f"PostgreSQL instances run on {nodes}")
    assert len(nodes) == POSTGRES_INSTANCES, f"Expected three PostgreSQL instances: {nodes}"


async def test_api_servers_share_object_storage(infrahub_ha_k8s):
    await check_api_servers_share_object_storage(infrahub_ha_k8s)


async def test_neo4j_writer_loss_and_recovery(infrahub_ha_k8s):
    await check_writer_loss_and_recovery(infrahub_ha_k8s)


async def test_valkey_master_loss_and_recovery(infrahub_ha_k8s):
    await check_valkey_master_loss_and_recovery(infrahub_ha_k8s)


async def test_postgresql_primary_loss_and_recovery(infrahub_ha_k8s):
    await check_postgresql_primary_loss_and_recovery(infrahub_ha_k8s)


async def test_object_storage_node_loss_and_recovery(infrahub_ha_k8s):
    await check_object_storage_node_loss_and_recovery(infrahub_ha_k8s)
