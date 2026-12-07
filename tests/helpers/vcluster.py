"""Create a vCluster on a Docker daemon that other CI jobs share."""

import subprocess
import sys
import time
from collections.abc import Callable, Sequence

# Docker's answer when the subnet that vCluster chose for its network is taken.
# Two jobs on the same self-hosted runner host can choose the same free subnet
# at the same moment, and the second one to create its network gets this error.
SUBNET_TAKEN = "Pool overlaps with other one on this address space"


def create_vcluster(
    create_cmd: Sequence[str],
    delete_cmd: Sequence[str],
    attempts: int = 3,
    delay: float = 10.0,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Run ``create_cmd``, and run it again when Docker rejects the subnet.

    Before each new attempt, ``delete_cmd`` removes what the failed attempt
    left, so the next one chooses a subnet again. Any other error, or the
    subnet error on the last attempt, raises ``CalledProcessError``.
    """
    for attempt in range(1, attempts + 1):
        result = run(list(create_cmd), capture_output=True, text=True, check=False)
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        if result.returncode == 0:
            return
        subnet_taken = SUBNET_TAKEN in result.stdout + result.stderr
        if not subnet_taken or attempt == attempts:
            raise subprocess.CalledProcessError(
                result.returncode, list(create_cmd), result.stdout, result.stderr
            )
        sys.stderr.write(
            f"The Docker subnet was taken (attempt {attempt} of {attempts}); "
            "deleting the vCluster and creating it again.\n"
        )
        run(list(delete_cmd), check=False)
        sleep(delay * attempt)
