"""Create a vCluster on a Docker daemon that other jobs share.

``vcluster create`` finds a free subnet with a temporary Docker network, removes that
network and creates its own network with the same subnet. A job that runs at the same
time can take the subnet in between, and ``vcluster create`` then fails. It skips these
steps when its network exists, so ``create_vcluster`` creates the network first and
retries with another subnet.

``subprocess.run(create_cmd, check=True)`` can replace ``create_vcluster`` once the
vCluster CLI retries on its own: https://github.com/loft-sh/vcluster/pull/3954
"""

import random
import subprocess
import time
import uuid
from collections.abc import Sequence

NETWORK_CREATE_ATTEMPTS = 10
MIN_RETRY_DELAY_SECONDS = 0.05
MAX_RETRY_DELAY_SECONDS = 0.25

SUBNET_TEMPLATE = "{{(index .IPAM.Config 0).Subnet}}"


def create_vcluster(create_cmd: Sequence[str], cluster_name: str) -> None:
    """Create the Docker network of the vCluster, then run ``create_cmd``.

    Raises:
        subprocess.CalledProcessError: A Docker command or ``create_cmd`` failed.

    """
    network = f"vcluster.{cluster_name}"
    _create_network(network)
    try:
        subprocess.run(create_cmd, check=True)
    except subprocess.CalledProcessError:
        # `vcluster delete` removes the network only when the control plane container exists.
        subprocess.run(["docker", "network", "rm", network], check=False)
        raise


def _create_network(network: str) -> None:
    for attempt in range(1, NETWORK_CREATE_ATTEMPTS + 1):
        subnet = _find_free_subnet(network)
        try:
            # vCluster gives its load balancers fixed IP addresses, which Docker only accepts
            # in a network that was created with an explicit subnet.
            _docker_network("create", "--subnet", subnet, network)
        except subprocess.CalledProcessError:
            if attempt == NETWORK_CREATE_ATTEMPTS:
                raise
            # A random delay keeps jobs that collided from retrying at the same moment.
            time.sleep(random.uniform(MIN_RETRY_DELAY_SECONDS, MAX_RETRY_DELAY_SECONDS))
        else:
            return


def _find_free_subnet(network: str) -> str:
    """Return a subnet that Docker considers free. It is not reserved for the caller."""
    probe = f"{network}-probe-{uuid.uuid4().hex[:8]}"
    _docker_network("create", probe)
    try:
        return _docker_network("inspect", "--format", SUBNET_TEMPLATE, probe)
    finally:
        _docker_network("rm", probe)


def _docker_network(*args: str) -> str:
    cmd = ["docker", "network", *args]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, text=True, check=True)
    return result.stdout.strip()
