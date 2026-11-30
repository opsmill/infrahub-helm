import json

import pytest
import yaml

from tests.helpers.telemetry import (
    ACTIVITY_SCRIPT,
    BUSY_SCRIPT,
    DEFAULT_ENDPOINT,
    check_rendered_telemetry,
    checksum,
    expected_container_cpu,
    parse_cpu,
    parse_memory,
    parse_neo4j_bytes,
    script_result,
    telemetry_values,
)

IMAGE = "registry.opsmill.io/opsmill/infrahub-enterprise:telemetry-abc"
ENDPOINT = "http://telemetry-capture.infrahub-ha.svc.cluster.local:8080/infrahub"


def _deployment(name: str, image: str, env: dict[str, str]) -> dict:
    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": name},
        "spec": {
            "template": {
                "spec": {
                    "containers": [
                        {
                            "name": name,
                            "image": image,
                            "env": [{"name": key, "value": value} for key, value in env.items()],
                        }
                    ]
                }
            }
        },
    }


def _manifests(env: dict[str, str]) -> str:
    return yaml.safe_dump_all(
        [
            _deployment("infrahub-ha-infrahub-server", IMAGE, env),
            _deployment("infrahub-ha-infrahub-task-worker", IMAGE, env),
            _deployment("prefect-server", IMAGE, env),
            _deployment("redis", "redis:8", {}),
        ]
    )


def test_rendered_chart_with_the_capture_endpoint_passes():
    env = {"INFRAHUB_TELEMETRY_OPTOUT": "false", "INFRAHUB_TELEMETRY_ENDPOINT": ENDPOINT}
    containers = check_rendered_telemetry(_manifests(env), image=IMAGE, endpoint=ENDPOINT)
    assert len(containers) == 3


@pytest.mark.parametrize(
    "env",
    [
        {"INFRAHUB_TELEMETRY_OPTOUT": "false"},
        {"INFRAHUB_TELEMETRY_OPTOUT": "false", "INFRAHUB_TELEMETRY_ENDPOINT": DEFAULT_ENDPOINT},
        {"INFRAHUB_TELEMETRY_ENDPOINT": ENDPOINT},
    ],
)
def test_rendered_chart_without_the_capture_endpoint_fails(env):
    with pytest.raises(AssertionError):
        check_rendered_telemetry(_manifests(env), image=IMAGE, endpoint=ENDPOINT)


def test_values_set_the_image_and_the_endpoint_everywhere():
    values = telemetry_values(IMAGE, ENDPOINT)["infrahub"]
    assert values["global"] == {"infrahubRepository": "opsmill/infrahub-enterprise", "infrahubTag": "telemetry-abc"}
    for component in ("infrahubServer", "infrahubTaskWorker"):
        assert values[component][component]["imageRegistry"] == "registry.opsmill.io"
        assert values[component][component]["env"]["INFRAHUB_TELEMETRY_ENDPOINT"] == ENDPOINT
        assert "limits" in values[component]["resources"]
    prefect = values["prefect-server"]
    assert prefect["global"]["prefect"]["image"]["repository"] == "registry.opsmill.io/opsmill/infrahub-enterprise"
    assert {"name": "INFRAHUB_TELEMETRY_ENDPOINT", "value": ENDPOINT} in prefect["server"]["env"]


def test_checksum_matches_the_way_infrahub_computes_it():
    data = {"b": 1, "a": [1.5, None, "x"]}
    # The endpoint receives compact JSON; the checksum is over Python's default form.
    body = json.dumps({"data": data}, separators=(",", ":"))
    assert checksum(json.loads(body)["data"]) == checksum(data)
    assert checksum({"a": 1, "b": 2}) != checksum({"b": 2, "a": 1})


def test_quantities():
    assert parse_cpu("1500m") == 1.5
    assert parse_cpu("2") == 2
    assert parse_memory("3Gi") == 3 * 2**30
    assert parse_memory("65843812Ki") == 65843812 * 1024
    assert parse_neo4j_bytes("512.00MiB") == 512 * 2**20
    assert parse_neo4j_bytes("256m") == 256 * 2**20
    assert parse_neo4j_bytes(None) is None


def test_expected_container_cpu():
    assert expected_container_cpu(1.5, node_cpus=16, pinned_cpus=16) == (2, 1)
    assert expected_container_cpu(2, node_cpus=16, pinned_cpus=16) == (2, 2)
    assert expected_container_cpu(0.25, node_cpus=16, pinned_cpus=16) == (1, 1)
    assert expected_container_cpu(None, node_cpus=16, pinned_cpus=4) == (None, 4)


def test_in_pod_scripts_compile():
    compile(ACTIVITY_SCRIPT, "activity", "exec")
    compile(BUSY_SCRIPT, "busy", "exec")


def test_script_result():
    assert script_result("log line\nRESULT [1, 2]\n") == [1, 2]
    with pytest.raises(AssertionError):
        script_result("no result")
