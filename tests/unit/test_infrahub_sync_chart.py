"""Render tests of the infrahub-sync chart.

Each test runs `helm template` on the local chart, with no cluster, and checks the rendered
manifests against the properties of the chart's contract.
"""

import base64
import json
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import pytest
import yaml

CHART = Path(__file__).resolve().parents[2] / "charts" / "infrahub-sync"

# Placeholder credentials for render tests. They are never used against a service.
TEST_CREDENTIAL = "test-" * 4
# A different placeholder, because the worker token must differ from the admin token, which
# several tests set to TEST_CREDENTIAL.
TEST_WORKER_TOKEN = "worker-test-" * 2
# The base64 encoding of 32 zero bytes: the shape of the key, not a key anyone uses.
TEST_ENCRYPTION_KEY = base64.b64encode(bytes(32)).decode()


@pytest.fixture(scope="session", autouse=True)
def chart_dependencies() -> None:
    """Download the chart's dependencies when `charts/` does not hold the pinned versions."""
    pinned = yaml.safe_load((CHART / "Chart.yaml").read_text())["dependencies"]
    if all(
        (CHART / "charts" / f"{entry['name']}-{entry['version']}.tgz").is_file()
        for entry in pinned
    ):
        return
    subprocess.run(["helm", "dependency", "update", str(CHART)], check=True)


def render(
    values: dict, *, expect_failure: bool = False, extra_args: tuple[str, ...] = ()
) -> list[dict] | str:
    """Render the chart with `values`, adding `extra_args` to `helm template`.

    Returns the parsed documents, empty ones left out. With `expect_failure`, the render must
    fail and the error text is returned instead.
    """
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
        yaml.safe_dump(values, handle)
        values_file = Path(handle.name)
    try:
        result = subprocess.run(
            [
                "helm",
                "template",
                "sync",
                str(CHART),
                "-f",
                str(values_file),
                *extra_args,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        values_file.unlink()
    if expect_failure:
        assert result.returncode != 0, "the render succeeded but a failure was expected"
        return result.stderr
    assert result.returncode == 0, result.stderr
    return [document for document in yaml.safe_load_all(result.stdout) if document]


def find(documents: list[dict], kind: str, name: str) -> dict | None:
    """Return the document of this kind and name, or None."""
    for document in documents:
        if document["kind"] == kind and document["metadata"]["name"] == name:
            return document
    return None


@pytest.fixture
def valid_values() -> dict:
    """Minimal valid values: the chart creates the Secret from test credentials."""
    return {
        "credentials": {
            "adminAccountPassword": TEST_CREDENTIAL,
            "encryptionKey": TEST_ENCRYPTION_KEY,
            "workerToken": TEST_WORKER_TOKEN,
            "prefectAuthString": f"prefect:{TEST_CREDENTIAL}",
            "s3AccessKey": TEST_CREDENTIAL,
            "s3SecretKey": TEST_CREDENTIAL,
            "postgresAdminPassword": TEST_CREDENTIAL,
            "productPassword": TEST_CREDENTIAL,
            "prefectPassword": TEST_CREDENTIAL,
        }
    }


@pytest.fixture
def existing_secret_values() -> dict:
    """Valid values that name an existing Secret instead of setting credentials."""
    return {
        "global": {"infrahubSync": {"existingSecret": "infrahub-sync"}},
        "postgresql": {},
    }


CREATED_SECRET = "sync-credentials"


def default_values() -> dict:
    """Return the values that the chart documents."""
    return yaml.safe_load((CHART / "values.yaml").read_text())


def set_sync_image(values: dict, repository: str, tag: str, prefect_tag: str | None = None) -> None:
    """Set the Sync image, and the same image for the Prefect server dependency."""
    values["image"] = {"repository": repository, "tag": tag}
    image = {"repository": repository, "prefectTag": tag if prefect_tag is None else prefect_tag}
    prefect = values.setdefault("prefect-server", {}).setdefault("global", {})
    prefect.setdefault("prefect", {})["image"] = image


def set_prefect_env(values: dict, **changes: str) -> None:
    """Change entries of the Prefect server environment. A list value replaces the whole list."""
    env = default_values()["prefect-server"]["global"]["prefect"]["env"]
    names = {entry["name"] for entry in env}
    assert set(changes) <= names
    for entry in env:
        if entry["name"] in changes:
            entry["value"] = changes[entry["name"]]
    prefect = values.setdefault("prefect-server", {}).setdefault("global", {})
    prefect.setdefault("prefect", {})["env"] = env


def use_external_postgresql(values: dict, secret: str) -> None:
    """Turn the bundled PostgreSQL off, as the README describes."""
    values["postgresql"] = {"enabled": False}
    values["prefect-server"] = {
        "externalDatabase": {
            "connectionString": "",
            "existingSecret": secret,
            "connectionStringSecretKey": "INFRAHUB_SYNC_PREFECT_DATABASE_URL",
        }
    }


# Harness self-tests


def test_lint_values_render():
    values = yaml.safe_load((CHART / "ci" / "lint-values.yaml").read_text())
    documents = render(values)
    assert find(documents, "ServiceAccount", "sync-infrahub-sync") is not None
    assert all(document["kind"] != "Secret" for document in documents)


def test_valid_values_create_the_secret_with_set_keys_only(valid_values):
    documents = render(valid_values)
    [secret] = [document for document in documents if document["kind"] == "Secret"]
    assert secret["metadata"]["name"] == CREATED_SECRET
    assert set(secret["data"]) == {
        "INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD",
        "INFRAHUB_SYNC_ENCRYPTION_KEY",
        "INFRAHUB_SYNC_WORKER_TOKEN",
        "INFRAHUB_SYNC_PREFECT_AUTH_STRING",
        "INFRAHUB_SYNC_S3_ACCESS_KEY",
        "INFRAHUB_SYNC_S3_SECRET_KEY",
        "INFRAHUB_SYNC_POSTGRES_ADMIN_PASSWORD",
        "INFRAHUB_SYNC_PRODUCT_PASSWORD",
        "INFRAHUB_SYNC_PREFECT_PASSWORD",
    }


def credential_secrets(documents: list[dict]) -> set[str]:
    """Return the name of every Secret that a container of the release reads."""
    return {
        entry["valueFrom"]["secretKeyRef"]["name"]
        for document in workloads(documents)
        for container in containers(document)
        for entry in container.get("env", [])
        if "secretKeyRef" in entry.get("valueFrom", {})
    }


@pytest.mark.parametrize("fullname_override", ["", "other"])
def test_every_pod_reads_the_secret_that_the_chart_creates(valid_values, fullname_override):
    """The dependencies cannot read `fullnameOverride`, so the Secret name must not follow it."""
    valid_values["fullnameOverride"] = fullname_override
    documents = render(valid_values)
    assert credential_secrets(documents) == {CREATED_SECRET}
    assert find(documents, "Secret", CREATED_SECRET) is not None


def test_one_value_names_the_existing_secret_of_every_pod(existing_secret_values):
    """The PostgreSQL and Prefect server dependencies read the global value too."""
    documents = render(existing_secret_values)
    assert credential_secrets(documents) == {"infrahub-sync"}
    assert all(document["kind"] != "Secret" for document in documents)


def test_the_former_existing_secret_value_is_refused(valid_values):
    """Without this refusal, Helm would ignore the value and the chart would ask for credentials."""
    valid_values["credentials"] = {"existingSecret": "my-secret"}
    error = render(valid_values, expect_failure=True)
    assert 'set global.infrahubSync.existingSecret to "my-secret" instead' in error


def postgresql_admin_references(documents: list[dict]) -> dict[str, dict]:
    """Return the administrator password reference of PostgreSQL and of `ensure-databases`."""
    server = main_container(workload(documents, "postgresql"))
    client = init_container(workload(documents, "bootstrap"), "ensure-databases")
    return {
        "server": env_value(server, "POSTGRES_PASSWORD")["valueFrom"]["secretKeyRef"],
        "client": env_value(client, "PGPASSWORD")["valueFrom"]["secretKeyRef"],
    }


def test_postgresql_and_its_client_read_the_same_password(valid_values):
    expected = {"name": CREATED_SECRET, "key": "INFRAHUB_SYNC_POSTGRES_ADMIN_PASSWORD"}
    assert postgresql_admin_references(render(valid_values)) == {
        "server": expected,
        "client": expected,
    }


def test_postgresql_and_its_client_read_the_same_existing_secret(existing_secret_values):
    existing_secret_values["postgresql"]["auth"] = {
        "existingSecret": "database-admin",
        "secretKeys": {"adminPasswordKey": "password"},
    }
    documents = render(existing_secret_values)
    expected = {"name": "database-admin", "key": "password"}
    assert postgresql_admin_references(documents) == {"server": expected, "client": expected}
    assert all(document["kind"] != "Secret" for document in documents)


def test_own_postgresql_admin_secret_needs_no_password_value(valid_values):
    del valid_values["credentials"]["postgresAdminPassword"]
    valid_values["postgresql"] = {"auth": {"existingSecret": "database-admin"}}
    documents = render(valid_values)
    assert [d["metadata"]["name"] for d in documents if d["kind"] == "Secret"] == [CREATED_SECRET]
    assert postgresql_admin_references(documents)["client"]["name"] == "database-admin"


def test_registry_login_failure_message_leaves_out_the_password():
    """The e2e harness reports a failed `docker login` with its stderr, never the password."""
    from tests.e2e.conftest import _login_failure_message

    password = TEST_CREDENTIAL
    message = _login_failure_message(
        "registry.example.com",
        f"Error response from daemon: login attempt with {password} failed: unauthorized\n",
        password,
    )
    assert message.startswith("docker login to registry.example.com failed: ")
    assert "unauthorized" in message
    assert password not in message
    assert _login_failure_message("registry.example.com", "", password).endswith(
        "no error output"
    )


def test_service_account_does_not_mount_its_token(existing_secret_values):
    documents = render(existing_secret_values)
    account = find(documents, "ServiceAccount", "sync-infrahub-sync")
    assert account["automountServiceAccountToken"] is False


# Refusals (part of RR-40 to RR-45)


@pytest.mark.parametrize(
    "value",
    [
        "adminAccountPassword",
        "encryptionKey",
        "workerToken",
        "prefectAuthString",
        "s3AccessKey",
        "s3SecretKey",
        "postgresAdminPassword",
        "productPassword",
        "prefectPassword",
    ],
)
def test_missing_required_credential_is_refused(valid_values, value):
    del valid_values["credentials"][value]
    error = render(valid_values, expect_failure=True)
    assert f"credentials.{value}" in error


@pytest.mark.parametrize(
    ("value", "credential", "message"),
    [
        ("adminAccountPassword", "short-pass1", "at least 12 characters"),
        ("adminAccountToken", "short-token-123", "at least 16 characters"),
        ("adminAccountToken", "ifs_pat_" + TEST_CREDENTIAL, "must not start with ifs_pat_"),
        ("adminAccountToken", "ifs_ses_" + TEST_CREDENTIAL, "must not start with ifs_pat_"),
    ],
    ids=["short-password", "short-token", "token-pat-prefix", "token-session-prefix"],
)
def test_bad_admin_account_credential_is_refused(valid_values, value, credential, message):
    valid_values["credentials"][value] = credential
    error = render(valid_values, expect_failure=True)
    assert f"credentials.{value} must" in error
    assert message in error
    assert credential not in error


def test_admin_account_credentials_of_minimum_length_render(valid_values):
    valid_values["credentials"]["adminAccountPassword"] = "p" * 12
    valid_values["credentials"]["adminAccountToken"] = "t" * 16
    render(valid_values)


@pytest.mark.parametrize(
    ("value", "credential", "message"),
    [
        ("workerToken", "short-token-123", "at least 16 characters"),
        ("workerToken", "ifs_pat_" + TEST_WORKER_TOKEN, "must not start with ifs_pat_"),
        ("workerToken", "ifs_ses_" + TEST_WORKER_TOKEN, "must not start with ifs_pat_"),
        ("workerToken", TEST_CREDENTIAL, "must differ from credentials.adminAccountToken"),
        ("encryptionKey", base64.b64encode(bytes(16)).decode(), "32 bytes, base64-encoded"),
        ("encryptionKey", base64.b64encode(bytes(33)).decode(), "32 bytes, base64-encoded"),
        ("encryptionKey", base64.urlsafe_b64encode(b"\xff" * 32).decode(), "32 bytes"),
        ("encryptionKey", "k" * 43 + "!", "32 bytes, base64-encoded"),
    ],
    ids=[
        "short-worker-token",
        "worker-token-pat-prefix",
        "worker-token-session-prefix",
        "worker-token-equals-admin-token",
        "key-16-bytes",
        "key-33-bytes",
        "key-url-safe-alphabet",
        "key-not-base64",
    ],
)
def test_bad_stored_credentials_setting_is_refused(valid_values, value, credential, message):
    valid_values["credentials"]["adminAccountToken"] = TEST_CREDENTIAL
    valid_values["credentials"][value] = credential
    error = render(valid_values, expect_failure=True)
    assert f"credentials.{value} must" in error
    assert message in error
    assert credential not in error


def test_worker_token_of_minimum_length_renders(valid_values):
    valid_values["credentials"]["workerToken"] = "w" * 16
    render(valid_values)


def test_stored_credentials_settings_are_not_checked_with_an_existing_secret(
    existing_secret_values,
):
    """The chart cannot read an existing Secret; the Sync API checks the values at start."""
    documents = render(existing_secret_values)
    assert all(document["kind"] != "Secret" for document in documents)


@pytest.mark.parametrize(
    "url",
    [
        "sync-api:8000",
        "ftp://sync-api:8000",
        "http://user:password@sync-api:8000",
        " http://sync-api:8000",
        "http://",
    ],
    ids=["no-scheme", "other-scheme", "user-info", "leading-space", "no-host"],
)
def test_bad_worker_api_url_is_refused(existing_secret_values, url):
    existing_secret_values["worker"] = {"apiUrl": url}
    error = render(existing_secret_values, expect_failure=True)
    assert "worker.apiUrl must be an http:// or https:// address" in error


@pytest.mark.parametrize("persistence", [False, True])
def test_several_workers_get_a_volume_each(existing_secret_values, persistence):
    existing_secret_values["worker"] = {
        "replicaCount": 3,
        "adapters": {"persistence": {"enabled": persistence}},
    }
    documents = render(existing_secret_values)
    worker = workload(documents, "worker")
    assert worker["spec"]["replicas"] == 3
    # No claim is shared: a claim comes from the StatefulSet's template, one for each pod.
    assert all(document["kind"] != "PersistentVolumeClaim" for document in documents)
    assert not any("persistentVolumeClaim" in volume for volume in pod_spec(worker)["volumes"])
    assert bool(worker["spec"].get("volumeClaimTemplates")) == persistence


def test_the_worker_stateful_set_names_its_headless_service(valid_values):
    documents = render(valid_values)
    worker = workload(documents, "worker")
    assert worker["kind"] == "StatefulSet"
    # `OrderedReady` would keep an upgrade from replacing a worker that does not start.
    assert worker["spec"]["podManagementPolicy"] == "Parallel"
    service = find(documents, "Service", worker["spec"]["serviceName"])
    assert service["spec"]["clusterIP"] == "None"
    labels = worker["spec"]["template"]["metadata"]["labels"]
    assert service["spec"]["selector"].items() <= labels.items()


def test_bad_addressing_style_is_refused(existing_secret_values):
    existing_secret_values["objectStore"] = {"enabled": False}
    existing_secret_values["s3"] = {
        "endpointUrl": "https://s3.example.com",
        "addressingStyle": "dns",
    }
    error = render(existing_secret_values, expect_failure=True)
    assert "s3.addressingStyle" in error


def test_rr41_endpoint_with_bundled_object_store_is_refused(existing_secret_values):
    existing_secret_values["s3"] = {"endpointUrl": "https://s3.example.com"}
    error = render(existing_secret_values, expect_failure=True)
    assert "s3.endpointUrl" in error
    assert "objectStore.enabled" in error


@pytest.mark.parametrize(
    ("block", "value"),
    [
        (("image",), 3.0),
        (("objectStore", "image"), 20261018),
    ],
    ids=["image.tag", "objectStore.image.tag"],
)
def test_unquoted_numeric_image_tag_is_refused(existing_secret_values, block, value):
    """A YAML number reaches the template as a float, so `3.0` would render as `3`."""
    target = existing_secret_values
    for key in block:
        target = target.setdefault(key, {})
    target["tag"] = value
    error = render(existing_secret_values, expect_failure=True)
    assert f"{'.'.join(block)}.tag must be a string" in error
    assert "%!" not in error


def test_unquoted_numeric_postgresql_tag_is_refused(existing_secret_values):
    """The schema of the PostgreSQL dependency refuses it, before this chart's own checks."""
    existing_secret_values["postgresql"]["image"] = {"tag": 17}
    error = render(existing_secret_values, expect_failure=True)
    assert "/image/tag" in error and "want string" in error


def test_quoted_numeric_image_tags_render_as_written(existing_secret_values):
    set_sync_image(existing_secret_values, "registry.opsmill.io/opsmill/infrahub-sync", "3.0")
    existing_secret_values["postgresql"]["image"] = {"tag": "17"}
    images = {
        container["image"]
        for document in render(existing_secret_values)
        if document["kind"] in WORKLOAD_KINDS
        for container in pod_spec(document)["containers"]
        + init_containers(document)
    }
    assert "registry.opsmill.io/opsmill/infrahub-sync:3.0" in images
    assert "docker.io/postgres:17" in images
    assert not any("%!" in image for image in images), images


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("image", "tag"), 0),
        (("credentials", "s3SecretKey"), 12345678),
        (("worker", "apiUrl"), 8000),
        (("s3", "bucket"), 20261018),
        (("s3", "prefix"), 3.10),
        (("settings", "workPool"), 20261018),
    ],
    ids=[
        "image.tag-zero",
        "credentials.s3SecretKey",
        "worker.apiUrl",
        "s3.bucket",
        "s3.prefix",
        "settings.workPool",
    ],
)
def test_unquoted_number_in_a_text_value_is_refused(valid_values, path, value):
    """A YAML number reaches the template as a float, so 12345678 would render as 1.2345678e+07."""
    target = valid_values
    for key in path[:-1]:
        target = target.setdefault(key, {})
    target[path[-1]] = value
    error = render(valid_values, expect_failure=True)
    assert f"{'.'.join(path)} must be a string" in error
    assert "%!" not in error


def test_wildcard_ingress_hostname_renders_with_tls(existing_secret_values):
    existing_secret_values["ingress"] = {
        "enabled": True,
        "hostname": "*.example.com",
        "tls": True,
        "extraHosts": [{"hostname": "*.example.org"}],
    }
    (ingress,) = [
        document
        for document in render(existing_secret_values)
        if document["kind"] == "Ingress"
    ]
    assert ingress["spec"]["tls"][0]["hosts"] == ["*.example.com", "*.example.org"]


def test_ingress_without_hostname_is_refused(existing_secret_values):
    existing_secret_values["ingress"] = {"enabled": True, "tls": True}
    error = render(existing_secret_values, expect_failure=True)
    assert "ingress.hostname" in error


# Helpers for the properties of a rendered release

FULLNAME = "sync-infrahub-sync"
WORKLOAD_KINDS = {
    "Deployment",
    "StatefulSet",
    "Job",
    "DaemonSet",
    "CronJob",
    "Pod",
    "ReplicaSet",
}
SYNC_COMPONENTS = ["api", "worker", "prefect-server", "bootstrap"]
# The components that this chart's own templates render from the Sync image.
OWN_SYNC_COMPONENTS = ["api", "worker", "bootstrap"]
SCRATCH_PATHS = {
    "/var/lib/infrahub-sync",
    "/var/lib/infrahub-sync/prefect",
    "/tmp/infrahub-sync",
}
REFERENCE = re.compile(r"\$\(([A-Za-z_][A-Za-z0-9_]*)\)")


def workloads(documents: list[dict]) -> list[dict]:
    """Return the documents that run pods."""
    return [document for document in documents if document["kind"] in WORKLOAD_KINDS]


def component_of(document: dict) -> str:
    """Return the component label of a document, or the name label of a dependency.

    The PostgreSQL dependency sets no component label. The component label of the Prefect server
    dependency is `server`.
    """
    labels = document["metadata"]["labels"]
    name = labels["app.kubernetes.io/name"]
    if name in {"postgresql", "prefect-server"}:
        return name
    return labels.get("app.kubernetes.io/component", name)


def workload(documents: list[dict], component: str) -> dict:
    """Return the one workload of this component."""
    matches = [
        document
        for document in workloads(documents)
        if component_of(document) == component
    ]
    assert len(matches) == 1, f"{len(matches)} workloads of component {component}"
    return matches[0]


def pod_spec(document: dict) -> dict:
    """Return the pod spec of a workload."""
    return document["spec"]["template"]["spec"]


def containers(document: dict) -> list[dict]:
    """Return the init containers and containers of a workload."""
    spec = pod_spec(document)
    return [*init_containers(document), *spec["containers"]]


def init_containers(document: dict) -> list[dict]:
    """Return the init containers of a workload. The PostgreSQL dependency renders `null`."""
    return pod_spec(document).get("initContainers") or []


def main_container(document: dict) -> dict:
    """Return the first (main) container of a workload."""
    return pod_spec(document)["containers"][0]


def env_value(container: dict, name: str) -> dict | None:
    """Return the env entry of this name, or None."""
    for entry in container.get("env", []):
        if entry["name"] == name:
            return entry
    return None


def secret_keys(document: dict) -> set[str]:
    """Return every Secret key that a container of the workload reads with secretKeyRef."""
    keys = set()
    for container in containers(document):
        for entry in container.get("env", []):
            reference = entry.get("valueFrom", {}).get("secretKeyRef")
            if reference:
                keys.add(reference["key"])
    return keys


def env_from_secrets(document: dict) -> set[str]:
    """Return the Secrets that a container of the workload reads with envFrom."""
    names = set()
    for container in containers(document):
        for source in container.get("envFrom", []):
            if "secretRef" in source:
                names.add(source["secretRef"]["name"])
    return names


def components_reading(documents: list[dict], key: str) -> set[str]:
    """Return the components whose pods read this key of a Secret."""
    return {
        component_of(document)
        for document in workloads(documents)
        if key in secret_keys(document)
    }


def resolve_port(container: dict, port: int | str) -> int:
    """Resolve a named container port to its number."""
    if isinstance(port, int):
        return port
    for entry in container.get("ports", []):
        if entry["name"] == port:
            return entry["containerPort"]
    raise AssertionError(f"no container port named {port}")


@pytest.fixture
def ca_values(valid_values) -> dict:
    """Valid values with one CA certificate."""
    valid_values["caCertificates"] = {
        "certificates": {
            "private-ca.pem": "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n"
        }
    }
    return valid_values


# Default release (RR-01 to RR-26)


@pytest.mark.parametrize("extra_args", [(), ("--is-upgrade",)], ids=["install", "upgrade"])
def test_rr01_release_holds_exactly_these_workloads(valid_values, extra_args):
    documents = render(valid_values, extra_args=extra_args)
    found = {
        (document["kind"], document["metadata"]["name"])
        for document in workloads(documents)
    }
    jobs = {name for kind, name in found if kind == "Job"}
    assert found - {("Job", name) for name in jobs} == {
        ("Deployment", f"{FULLNAME}-api"),
        ("Deployment", "sync-prefect-server"),
        ("StatefulSet", f"{FULLNAME}-worker"),
        ("StatefulSet", "sync-postgresql"),
        ("StatefulSet", f"{FULLNAME}-object-store"),
    }
    assert len(jobs) == 1
    assert re.fullmatch(rf"{FULLNAME}-bootstrap-[0-9a-f]{{8}}", jobs.pop())


@pytest.mark.parametrize(("tag", "expected_tag"), [("", "3.0.0a8"), ("3.1.0", "3.1.0")])
def test_rr02_sync_containers_use_the_sync_image(valid_values, tag, expected_tag):
    set_sync_image(valid_values, "registry.example.com/sync", tag, prefect_tag=expected_tag)
    documents = render(valid_values)
    repositories = set()
    for document in workloads(documents):
        for container in containers(document):
            image = container["image"]
            repositories.add(image.split("@")[0].rsplit(":", 1)[0])
            assert "prefecthq" not in image
            assert "bitnami" not in image
            # The PostgreSQL wait and `ensure-databases` run from the PostgreSQL image.
            if (
                component_of(document) in SYNC_COMPONENTS
                and container["name"] not in POSTGRESQL_IMAGE_INIT_CONTAINERS
            ):
                assert image == f"registry.example.com/sync:{expected_tag}", container[
                    "name"
                ]
    assert repositories == {
        "registry.example.com/sync",
        "docker.io/postgres",
        "pgsty/silo",
    }


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"image": {"tag": "9.9.9"}}, "registry.opsmill.io/opsmill/infrahub-sync:9.9.9"),
        ({"image": {"repository": "registry.example.com/sync"}}, "registry.example.com/sync:3.0.0a8"),
    ],
    ids=["tag", "repository"],
)
def test_another_image_for_the_prefect_server_is_refused(valid_values, values, expected):
    """The client and the server of Prefect ship together in the Sync image (ADR 0019)."""
    valid_values.update(values)
    error = render(valid_values, expect_failure=True)
    assert f'the Prefect server must run the Sync image "{expected}"' in error
    assert "prefect-server.global.prefect.image.prefectTag" in error


def test_the_default_prefect_image_is_the_default_sync_image():
    """`scripts/bump_chart.py` updates both when it moves `appVersion`."""
    values = default_values()
    image = values["prefect-server"]["global"]["prefect"]["image"]
    app_version = yaml.safe_load((CHART / "Chart.yaml").read_text())["appVersion"]
    assert (image["repository"], image["prefectTag"]) == (values["image"]["repository"], app_version)


@pytest.mark.parametrize("component", ["postgresql", "object-store"])
def test_rr03_bundled_images_are_pinned_by_digest(valid_values, component):
    documents = render(valid_values)
    image = main_container(workload(documents, component))["image"]
    assert re.search(r"@sha256:[0-9a-f]{64}$", image)


@pytest.mark.parametrize("pull_secrets", [[], [{"name": "registry-credentials"}]])
def test_rr04_image_pull_secrets_in_every_pod(valid_values, pull_secrets):
    """The dependencies cannot read `imagePullSecrets`, so each has a value of its own."""
    valid_values["imagePullSecrets"] = pull_secrets
    valid_values["postgresql"] = {"image": {"pullSecrets": pull_secrets}}
    names = [secret["name"] for secret in pull_secrets]
    valid_values["prefect-server"] = {"global": {"prefect": {"image": {"pullSecrets": names}}}}
    documents = render(valid_values)
    for document in workloads(documents):
        assert pod_spec(document).get("imagePullSecrets", []) == pull_secrets, (
            component_of(document)
        )


@pytest.mark.parametrize("component", SYNC_COMPONENTS)
def test_rr05_sync_containers_are_locked_down(valid_values, component):
    document = workload(render(valid_values), component)
    pod_context = pod_spec(document)["securityContext"]
    assert pod_context["runAsNonRoot"] is True
    assert pod_context["runAsUser"] == 10001
    assert pod_context["runAsGroup"] == 10001
    for container in containers(document):
        context = container["securityContext"]
        assert context["readOnlyRootFilesystem"] is True, container["name"]
        assert context["allowPrivilegeEscalation"] is False, container["name"]
        assert context["capabilities"]["drop"] == ["ALL"], container["name"]


@pytest.mark.parametrize("with_ca", [False, True])
@pytest.mark.parametrize("component", OWN_SYNC_COMPONENTS)
def test_rr06_sync_pods_mount_only_scratch_and_ca(ca_values, component, with_ca):
    if not with_ca:
        del ca_values["caCertificates"]
    document = workload(render(ca_values), component)
    # The bootstrap Job's `ensure-databases` volumes are checked in their own test.
    volumes = [
        volume
        for volume in pod_spec(document)["volumes"]
        if volume["name"] not in ENSURE_DATABASES_VOLUMES
        and volume["name"] != "adapter-unpack"
    ]
    scratch = [volume for volume in volumes if "emptyDir" in volume]
    others = [volume for volume in volumes if "emptyDir" not in volume]
    assert len(scratch) == 3
    assert all(volume["emptyDir"] == {"medium": "Memory"} for volume in scratch)
    if with_ca:
        assert others == [
            {"name": "ca-certificates", "configMap": {"name": f"{FULLNAME}-ca"}}
        ]
    else:
        assert others == []
    scratch_names = {volume["name"] for volume in scratch}
    mounted = {
        mount["mountPath"]
        for container in containers(document)
        for mount in container.get("volumeMounts", [])
        if mount["name"] in scratch_names
    }
    assert mounted == SCRATCH_PATHS


def test_rr06_prefect_server_mounts_only_scratch(ca_values):
    document = workload(render(ca_values), "prefect-server")
    assert pod_spec(document)["volumes"] == [{"name": "scratch", "emptyDir": {}}]
    container = main_container(document)
    mounted = {mount["mountPath"] for mount in container["volumeMounts"]}
    assert mounted == {"/home/prefect", "/tmp", "/ui_build"}
    # The root file system is read-only, so Prefect must write below these mounts.
    assert env_value(container, "PREFECT_HOME")["value"].startswith("/home/prefect/")
    assert env_value(container, "TMPDIR")["value"] == "/tmp"


def test_rr07_api_and_worker_share_no_volume_source(valid_values):
    documents = render(valid_values)

    def sources(component: str) -> list[str]:
        volumes = pod_spec(workload(documents, component))["volumes"]
        return [
            json.dumps({k: v for k, v in volume.items() if k != "name"}, sort_keys=True)
            for volume in volumes
            if "emptyDir" not in volume
        ]

    assert not set(sources("api")) & set(sources("worker"))


def test_rr08_only_the_stores_claim_volumes_by_default(valid_values):
    documents = render(valid_values)
    claiming = {
        component_of(document)
        for document in workloads(documents)
        if document["spec"].get("volumeClaimTemplates")
    }
    assert claiming == {"postgresql", "object-store"}
    for document in workloads(documents):
        for volume in pod_spec(document).get("volumes", []):
            assert "persistentVolumeClaim" not in volume
            assert "hostPath" not in volume


def test_rr09_no_pod_mounts_a_service_account_token(valid_values):
    for document in workloads(render(valid_values)):
        assert pod_spec(document)["automountServiceAccountToken"] is False, (
            component_of(document)
        )


def test_rr10_no_credential_value_with_an_existing_secret(valid_values):
    valid_values["global"] = {"infrahubSync": {"existingSecret": "infrahub-sync"}}
    documents = render(valid_values)
    text = yaml.safe_dump_all(documents)
    for value in (TEST_CREDENTIAL, TEST_WORKER_TOKEN, TEST_ENCRYPTION_KEY):
        assert value not in text
        assert base64.b64encode(value.encode()).decode() not in text
    assert all(document["kind"] != "Secret" for document in documents)


def test_rr10_credentials_never_in_a_config_map_or_env_value(valid_values):
    documents = render(valid_values)
    for value in (TEST_CREDENTIAL, TEST_WORKER_TOKEN, TEST_ENCRYPTION_KEY):
        for document in documents:
            if document["kind"] == "ConfigMap":
                assert value not in json.dumps(document)
        for document in workloads(documents):
            for container in containers(document):
                for entry in container.get("env", []):
                    assert value not in str(entry.get("value", "")), entry["name"]
                assert value not in json.dumps(container.get("command", []))
                assert value not in json.dumps(container.get("args", []))


def test_rr11_prefect_api_credential_reaches_only_its_clients(valid_values):
    documents = render(valid_values)
    assert components_reading(documents, "INFRAHUB_SYNC_PREFECT_AUTH_STRING") == set(
        SYNC_COMPONENTS
    )


@pytest.mark.parametrize(
    ("postgresql", "key", "expected"),
    [
        # The bootstrap Job's `ensure-databases` init container creates the Prefect role.
        (True, "INFRAHUB_SYNC_PREFECT_PASSWORD", {"prefect-server", "bootstrap"}),
        (False, "INFRAHUB_SYNC_PREFECT_DATABASE_URL", {"prefect-server"}),
    ],
)
def test_rr12_prefect_database_credential_reaches_only_bootstrap_and_prefect(
    existing_secret_values, postgresql, key, expected
):
    if not postgresql:
        use_external_postgresql(existing_secret_values, "infrahub-sync")
    documents = render(existing_secret_values)
    assert components_reading(documents, key) == expected


@pytest.mark.parametrize(
    "key", ["INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD", "INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN"]
)
def test_rr13_admin_account_credentials_reach_only_the_api(valid_values, key):
    valid_values["credentials"]["adminAccountToken"] = TEST_CREDENTIAL
    documents = render(valid_values)
    assert components_reading(documents, key) == {"api"}


def test_rr13_no_component_reads_the_removed_bearer_tokens(valid_values):
    documents = render(valid_values)
    assert components_reading(documents, "INFRAHUB_SYNC_SERVICE_BEARER_TOKENS") == set()


@pytest.mark.parametrize("token", ["", TEST_CREDENTIAL])
def test_rr13_admin_token_is_optional(valid_values, token):
    """The token key is optional in the Secret, so an existing Secret may leave it out."""
    valid_values["credentials"]["adminAccountToken"] = token
    documents = render(valid_values)
    secret = find(documents, "Secret", CREATED_SECRET)
    assert ("INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN" in secret["data"]) == bool(token)
    api = main_container(workload(documents, "api"))
    entry = env_value(api, "INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN")
    assert entry["valueFrom"]["secretKeyRef"]["optional"] is True
    password = env_value(api, "INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD")
    assert "optional" not in password["valueFrom"]["secretKeyRef"]


def test_rr14_encryption_key_reaches_only_the_api(valid_values):
    documents = render(valid_values)
    assert components_reading(documents, "INFRAHUB_SYNC_ENCRYPTION_KEY") == {"api"}


def test_rr14_worker_token_reaches_only_the_api_and_the_worker(valid_values):
    documents = render(valid_values)
    assert components_reading(documents, "INFRAHUB_SYNC_WORKER_TOKEN") == {"api", "worker"}


@pytest.mark.parametrize("key", ["INFRAHUB_SYNC_ENCRYPTION_KEY", "INFRAHUB_SYNC_WORKER_TOKEN"])
def test_rr14_stored_credentials_keys_are_required_in_an_existing_secret(
    existing_secret_values, key
):
    """A required key is not optional, so Kubernetes names a key missing from the Secret."""
    documents = render(existing_secret_values)
    for component in components_reading(documents, key):
        entry = env_value(main_container(workload(documents, component)), key)
        assert entry["valueFrom"]["secretKeyRef"] == {"name": "infrahub-sync", "key": key}


def test_rr14_no_component_reads_a_credential_variable(valid_values):
    """Source and destination credentials are stored in the Sync API, not given as variables."""
    documents = render(valid_values)
    for document in workloads(documents):
        for container in containers(document):
            for entry in container.get("env", []):
                assert not entry["name"].startswith("INFRAHUB_SYNC_CREDENTIAL_"), entry["name"]
    assert components_reading(documents, "INFRAHUB_SYNC_CREDENTIAL_INFRAHUB_API_TOKEN") == set()


def test_no_component_reads_a_secret_with_env_from(valid_values):
    for document in workloads(render(valid_values)):
        assert env_from_secrets(document) == set(), component_of(document)


@pytest.mark.parametrize("fullname_override", ["", "object"])
def test_worker_reaches_the_api_service_of_the_release_by_default(
    valid_values, fullname_override
):
    valid_values["fullnameOverride"] = fullname_override
    fullname = fullname_override or FULLNAME
    documents = render(valid_values)
    service = find(documents, "Service", f"{fullname}-api")
    port = service["spec"]["ports"][0]["port"]
    worker = main_container(workload(documents, "worker"))
    assert env_value(worker, "INFRAHUB_SYNC_API_URL")["value"] == f"http://{fullname}-api:{port}"
    assert env_value(main_container(workload(documents, "api")), "INFRAHUB_SYNC_API_URL") is None


def test_worker_api_url_follows_the_api_service_port(valid_values):
    valid_values["api"] = {"service": {"port": 9000}}
    worker = main_container(workload(render(valid_values), "worker"))
    assert env_value(worker, "INFRAHUB_SYNC_API_URL")["value"] == f"http://{FULLNAME}-api:9000"


@pytest.mark.parametrize(
    "url", ["https://sync-api.example.com", "https://sync-api.example.com:8443/"]
)
def test_worker_api_url_can_be_overridden(valid_values, url):
    valid_values["worker"] = {"apiUrl": url}
    worker = main_container(workload(render(valid_values), "worker"))
    assert env_value(worker, "INFRAHUB_SYNC_API_URL")["value"] == url


def test_rr15_prefect_server_command_and_settings(valid_values):
    container = main_container(workload(render(valid_values), "prefect-server"))
    assert [*container.get("command", []), *container.get("args", [])] == [
        *TINI,
        "uvicorn",
        "--host",
        "0.0.0.0",
        "--port",
        "4200",
        "--factory",
        "infrahub_sync.service.prefect_server:create_prefect_app",
    ]
    assert env_value(container, "PREFECT_UI_ENABLED")["value"] == "false"
    assert env_value(container, "PREFECT_SERVER_ANALYTICS_ENABLED")["value"] == "false"
    auth = env_value(container, "PREFECT_SERVER_API_AUTH_STRING")
    assert (
        auth["valueFrom"]["secretKeyRef"]["key"] == "INFRAHUB_SYNC_PREFECT_AUTH_STRING"
    )


def test_rr16_one_pool_name_for_api_worker_and_bootstrap(valid_values):
    valid_values["settings"] = {"workPool": "custom-pool"}
    documents = render(valid_values)
    worker = main_container(workload(documents, "worker"))
    assert [*worker.get("command", []), *worker.get("args", [])] == [
        *TINI,
        "python",
        "-m",
        "infrahub_sync.service.worker",
        "--pool",
        "custom-pool",
    ]
    for component in ("api", "worker", "bootstrap"):
        container = main_container(workload(documents, component))
        assert (
            env_value(container, "INFRAHUB_SYNC_SERVICE_WORK_POOL")["value"]
            == "custom-pool"
        )


@pytest.mark.parametrize(
    ("component", "readiness", "liveness", "port"),
    [
        ("api", "/api/version", "/api/version", 8000),
        ("prefect-server", "/api/ready", "/api/health", 4200),
    ],
)
def test_rr17_probes(valid_values, component, readiness, liveness, port):
    container = main_container(workload(render(valid_values), component))
    for probe, path in (("readinessProbe", readiness), ("livenessProbe", liveness)):
        http = container[probe]["httpGet"]
        assert http["path"] == path
        assert resolve_port(container, http["port"]) == port


TINI = ["/usr/bin/tini", "-g", "--"]


@pytest.mark.parametrize(
    ("component", "module"),
    [
        ("api", "infrahub_sync.service.serve"),
        ("worker", "infrahub_sync.service.worker"),
        ("bootstrap", "infrahub_sync.service.bootstrap"),
    ],
)
def test_sync_commands_run_under_tini(valid_values, component, module):
    """A Kubernetes command replaces the image entrypoint, so the chart names tini itself."""
    container = main_container(workload(render(valid_values), component))
    assert "args" not in container
    assert container["command"][:6] == [*TINI, "python", "-m", module]


def test_every_sync_image_container_but_the_waits_runs_under_tini(valid_values):
    """Only the short wait init containers start without tini."""
    documents = render(valid_values)
    for document in workloads(documents):
        for container in pod_spec(document)["containers"]:
            if "infrahub-sync" in container["image"]:
                assert container["command"][:3] == TINI, component_of(document)


@pytest.mark.parametrize("component", ["api", "worker"])
def test_rr19_api_and_worker_have_no_init_container(valid_values, component):
    assert "initContainers" not in pod_spec(workload(render(valid_values), component))


@pytest.mark.parametrize("external", [False, True])
@pytest.mark.parametrize("component", ["api", "worker"])
def test_rr19_api_and_worker_receive_the_product_database_url(
    request, component, external
):
    """The start check reads the bootstrap record from the product database."""
    # external_postgresql_values changes valid_values in place, so request only one of them.
    values = request.getfixturevalue(
        "external_postgresql_values" if external else "valid_values"
    )
    container = main_container(workload(render(values), component))
    assert env_value(container, "INFRAHUB_SYNC_DATABASE_URL") is not None


def test_rr19_bootstrap_is_a_plain_job_and_no_init_container(valid_values):
    documents = render(valid_values)
    for document in workloads(documents):
        for container in init_containers(document):
            assert "infrahub_sync.service.bootstrap" not in json.dumps(container), (
                component_of(document)
            )
    job = workload(documents, "bootstrap")
    assert job["kind"] == "Job"
    assert not any(
        key.startswith("helm.sh/hook")
        for key in job["metadata"].get("annotations", {}) or {}
    )
    assert pod_spec(job)["restartPolicy"] == "OnFailure"
    assert job["spec"]["backoffLimit"] == 6
    assert main_container(job)["command"] == [
        *TINI,
        "python",
        "-m",
        "infrahub_sync.service.bootstrap",
    ]
    assert [container["name"] for container in pod_spec(job)["initContainers"]] == [
        "wait-for-postgresql",
        "ensure-databases",
        "wait-for-object-store",
        "wait-for-prefect",
    ]


POSTGRESQL_IMAGE_INIT_CONTAINERS = {
    "wait-for-postgresql",
    "ensure-databases",
}
ENSURE_DATABASES_VOLUMES = {"databases-script", "ensure-databases-tmp"}


def init_container(document, name):
    return next(c for c in pod_spec(document)["initContainers"] if c["name"] == name)


def test_bootstrap_with_external_stores_waits_only_for_prefect(external_postgresql_values):
    external_postgresql_values["objectStore"] = {"enabled": False}
    external_postgresql_values.setdefault("s3", {})["endpointUrl"] = "https://s3.example.com"
    job = workload(render(external_postgresql_values), "bootstrap")
    assert [c["name"] for c in pod_spec(job)["initContainers"]] == ["wait-for-prefect"]
    names = {volume["name"] for volume in pod_spec(job)["volumes"]}
    assert not names & ENSURE_DATABASES_VOLUMES


def test_ensure_databases_runs_its_script_as_the_administrator(valid_values):
    documents = render(valid_values)
    job = workload(documents, "bootstrap")
    container = init_container(job, "ensure-databases")
    assert container["command"] == ["/bin/sh", "/scripts/databases.sh"]
    assert env_value(container, "PGHOST")["value"] == "sync-postgresql"
    assert find(documents, "Service", "sync-postgresql") is not None
    assert env_value(container, "PGUSER")["value"] == "postgres"
    assert env_value(container, "PGDATABASE")["value"] == "postgres"
    assert (
        env_value(container, "PGPASSWORD")["valueFrom"]["secretKeyRef"]["key"]
        == "INFRAHUB_SYNC_POSTGRES_ADMIN_PASSWORD"
    )
    for name in ("INFRAHUB_SYNC_PRODUCT_ROLE", "INFRAHUB_SYNC_PREFECT_DATABASE"):
        assert env_value(container, name) is not None, name
    volumes = {volume["name"]: volume for volume in pod_spec(job)["volumes"]}
    assert volumes["databases-script"]["configMap"] == {
        "name": f"{FULLNAME}-databases",
        "defaultMode": 0o555,
    }
    script = find(documents, "ConfigMap", f"{FULLNAME}-databases")["data"]["databases.sh"]
    assert "$$" not in script
    assert '"${INFRAHUB_SYNC_PRODUCT_ROLE}"' in script
    assert TEST_CREDENTIAL not in json.dumps(container)


def test_postgresql_values_reach_every_client(valid_values):
    """A changed name, port, role or image of the dependency applies to the clients too."""
    valid_values["postgresql"] = {
        "fullnameOverride": "database",
        "service": {"port": 6432},
        "auth": {"username": "root"},
        "image": {"registry": "registry.example.com", "tag": "16.9"},
    }
    set_prefect_env(valid_values, PGHOST="database", PGPORT="6432")
    documents = render(valid_values)
    assert find(documents, "Service", "database")["spec"]["ports"][0]["port"] == 6432
    for component in ("api", "worker", "bootstrap"):
        container = main_container(workload(documents, component))
        url = env_value(container, "INFRAHUB_SYNC_DATABASE_URL")["value"]
        assert url.endswith("@database:6432/infrahub_sync"), url
    prefect = main_container(workload(documents, "prefect-server"))
    assert env_value(prefect, "PGHOST")["value"] == "database"
    assert env_value(prefect, "PGPORT")["value"] == "6432"
    job = workload(documents, "bootstrap")
    container = init_container(job, "ensure-databases")
    assert env_value(container, "PGHOST")["value"] == "database"
    assert env_value(container, "PGPORT")["value"] == "6432"
    assert container["image"] == "registry.example.com/postgres:16.9"
    assert env_value(container, "PGUSER")["value"] == "root"
    assert init_container(job, "wait-for-postgresql")["command"][-4:] == [
        "database", "6432", "600", "root",
    ]


def test_every_documented_postgresql_value_reaches_the_dependency(valid_values):
    """The dependency accepts unknown keys, so a key that it renames would have no effect."""
    toleration = {"key": "sentinel", "operator": "Exists"}
    affinity = {"nodeAffinity": {"requiredDuringSchedulingIgnoredDuringExecution": {
        "nodeSelectorTerms": [{"matchExpressions": [{"key": "sentinel", "operator": "Exists"}]}]
    }}}
    values = {
        "image": {"imagePullPolicy": "Always", "pullSecrets": [{"name": "sentinel"}]},
        "persistence": {"size": "77Gi", "storageClass": "sentinel"},
        "podSecurityContext": {"fsGroup": 7070},
        "containerSecurityContext": {"runAsUser": 7071},
        "global": {"enableServiceLinks": True},
        "resources": {"requests": {"cpu": "77m"}},
        "nodeSelector": {"sentinel": "node"},
        "tolerations": [toleration],
        "affinity": affinity,
        "podAnnotations": {"sentinel": "annotation"},
        "podLabels": {"sentinel": "label"},
    }
    documented = default_values()["postgresql"]
    # The other tests cover the roles, the databases and the `auth` values.
    own = {"enabled", "productRole", "productDatabase", "auth"}
    assert set(values) == set(documented) - own
    valid_values["postgresql"] = values
    statefulset = workload(render(valid_values), "postgresql")
    spec, container = pod_spec(statefulset), main_container(statefulset)
    metadata = statefulset["spec"]["template"]["metadata"]
    [claim] = statefulset["spec"]["volumeClaimTemplates"]
    assert container["imagePullPolicy"] == "Always"
    assert spec["imagePullSecrets"] == [{"name": "sentinel"}]
    assert claim["spec"]["resources"]["requests"]["storage"] == "77Gi"
    assert claim["spec"]["storageClassName"] == "sentinel"
    assert spec["securityContext"]["fsGroup"] == 7070
    assert container["securityContext"]["runAsUser"] == 7071
    assert spec["enableServiceLinks"] is True
    assert container["resources"] == {"requests": {"cpu": "77m"}}
    assert spec["nodeSelector"] == {"sentinel": "node"}
    assert spec["tolerations"] == [toleration]
    assert spec["affinity"] == affinity
    assert metadata["annotations"]["sentinel"] == "annotation"
    assert metadata["labels"]["sentinel"] == "label"


@pytest.mark.parametrize(
    "postgresql",
    [{"fullnameOverride": "database"}, {"service": {"port": 6432}}],
    ids=["name", "port"],
)
def test_a_prefect_server_that_connects_elsewhere_is_refused(valid_values, postgresql):
    """The Prefect server dependency cannot read the name and the port of PostgreSQL."""
    valid_values["postgresql"] = postgresql
    error = render(valid_values, expect_failure=True)
    assert 'the Prefect server connects to "sync-postgresql:5432"' in error
    assert "prefect-server.global.prefect.env" in error


def test_the_prefect_server_connects_as_the_role_that_the_bootstrap_creates(valid_values):
    documents = render(valid_values)
    prefect = workload(documents, "prefect-server")
    container = main_container(prefect)
    # asyncpg reads the address and the credentials that this URL leaves out from `PG*`.
    url = env_value(container, "PREFECT_SERVER_DATABASE_CONNECTION_URL")
    assert url["value"] == "postgresql+asyncpg://"
    ensure = init_container(workload(documents, "bootstrap"), "ensure-databases")
    for variable, created in (
        ("PGHOST", "PGHOST"),
        ("PGPORT", "PGPORT"),
        ("PGUSER", "INFRAHUB_SYNC_PREFECT_ROLE"),
        ("PGDATABASE", "INFRAHUB_SYNC_PREFECT_DATABASE"),
    ):
        assert env_value(container, variable)["value"] == env_value(ensure, created)["value"]
    assert secret_keys(prefect) == {
        "INFRAHUB_SYNC_PREFECT_PASSWORD",
        "INFRAHUB_SYNC_PREFECT_AUTH_STRING",
    }


def test_every_documented_prefect_server_value_reaches_the_dependency(valid_values):
    """The dependency accepts unknown keys, so a key that it renames would have no effect."""
    documented = default_values()["prefect-server"]
    assert set(documented) == {
        "fullnameOverride", "global", "server", "serviceAccount", "externalDatabase", "secret",
        "postgresql",
    }
    assert set(documented["global"]["prefect"]) == {"image", "env"}
    values = {
        "command": ["sentinel-command"],
        "args": ["sentinel-argument"],
        "env": [{"name": "SENTINEL", "value": "1"}],
        "updateStrategy": {"type": "RollingUpdate"},
        "automountServiceAccountToken": True,
        "podSecurityContext": {"fsGroup": 7070},
        "containerSecurityContext": {"runAsUser": 7071},
        "uiConfig": {"enabled": True, "prefectUiApiUrl": "https://prefect.example.com/api"},
    }
    assert set(values) == set(documented["server"])
    assert set(values["uiConfig"]) == set(documented["server"]["uiConfig"])
    valid_values["prefect-server"] = {
        "server": values,
        "serviceAccount": {"create": True},
        "global": {"prefect": {"image": {"pullPolicy": "Always"}}},
    }
    documents = render(valid_values)
    deployment = workload(documents, "prefect-server")
    spec, container = pod_spec(deployment), main_container(deployment)
    assert container["imagePullPolicy"] == "Always"
    assert container["command"] == ["sentinel-command"]
    assert container["args"] == ["sentinel-argument"]
    assert env_value(container, "SENTINEL")["value"] == "1"
    # An operator's entry adds to the environment that the server needs.
    assert env_value(container, "PREFECT_SERVER_API_AUTH_STRING") is not None
    assert env_value(container, "PREFECT_UI_ENABLED")["value"] == "true"
    assert env_value(container, "PREFECT_UI_API_URL")["value"] == "https://prefect.example.com/api"
    assert deployment["spec"]["strategy"]["type"] == "RollingUpdate"
    assert spec["automountServiceAccountToken"] is True
    assert spec["securityContext"]["fsGroup"] == 7070
    assert container["securityContext"]["runAsUser"] == 7071
    assert find(documents, "ServiceAccount", spec["serviceAccountName"]) is not None


def test_the_prefect_clients_follow_the_name_and_port_of_the_server(valid_values):
    valid_values["prefect-server"] = {"fullnameOverride": "flows", "service": {"port": 4300}}
    documents = render(valid_values)
    assert find(documents, "Service", "flows")["spec"]["ports"][0]["port"] == 4300
    for component in OWN_SYNC_COMPONENTS:
        container = main_container(workload(documents, component))
        assert env_value(container, "PREFECT_API_URL")["value"] == "http://flows:4300/api"
    wait = init_container(workload(documents, "bootstrap"), "wait-for-prefect")
    assert "http://flows:4300/api/health" in wait["command"]


def test_no_container_defines_a_variable_twice(valid_values):
    """Helm 4 applies on the server side, which refuses a duplicate name."""
    for document in workloads(render(valid_values)):
        for container in containers(document):
            names = [entry["name"] for entry in container.get("env", [])]
            assert len(names) == len(set(names)), f"{component_of(document)}/{container['name']}"


def test_another_postgresql_port_gives_a_new_bootstrap_job(valid_values):
    before = bootstrap_job_name(valid_values)
    valid_values["postgresql"] = {"service": {"port": 6432}}
    set_prefect_env(valid_values, PGPORT="6432")
    assert bootstrap_job_name(valid_values) != before


def test_a_renamed_role_gives_a_new_bootstrap_job(valid_values):
    """A new Job name runs `ensure-databases` again, so the renamed role is created."""
    before = workload(render(valid_values), "bootstrap")["metadata"]["name"]
    valid_values.setdefault("postgresql", {})["productRole"] = "renamed"
    after = workload(render(valid_values), "bootstrap")["metadata"]["name"]
    assert before != after


def test_the_object_store_wait_probes_its_readiness_endpoint(valid_values):
    container = init_container(
        workload(render(valid_values), "bootstrap"), "wait-for-object-store"
    )
    assert (
        f"http://{FULLNAME}-object-store:9000/minio/health/ready" in container["command"]
    )


@pytest.mark.parametrize("name", ["wait-for-prefect", "wait-for-object-store"])
def test_http_waits_run_under_tini(valid_values, name):
    container = init_container(workload(render(valid_values), "bootstrap"), name)
    assert container["command"][:3] == TINI


def test_every_init_container_sets_resources(valid_values):
    expected = {"requests": {"cpu": "10m", "memory": "64Mi"}, "limits": {"memory": "128Mi"}}
    for document in workloads(render(valid_values)):
        for container in init_containers(document):
            assert container["resources"] == expected, container["name"]


def test_init_container_resources_follow_the_value(valid_values):
    """Helm merges the given map into the default, as for any map value."""
    valid_values["initContainer"] = {"resources": {"requests": {"cpu": "50m"}}}
    expected = {"requests": {"cpu": "50m", "memory": "64Mi"}, "limits": {"memory": "128Mi"}}
    for document in workloads(render(valid_values)):
        for container in init_containers(document):
            assert container["resources"] == expected, container["name"]


@pytest.mark.parametrize("fullname_override", ["", "object"])
def test_rr20_endpoint_is_the_release_object_store(valid_values, fullname_override):
    valid_values["fullnameOverride"] = fullname_override
    fullname = fullname_override or FULLNAME
    documents = render(valid_values)
    for component in ("api", "worker", "bootstrap"):
        container = main_container(workload(documents, component))
        endpoint = env_value(container, "INFRAHUB_SYNC_S3_ENDPOINT_URL")["value"]
        assert endpoint == f"http://{fullname}-object-store:9000"
        assert urlparse(endpoint).hostname != "object-store"
    assert find(documents, "Service", f"{fullname}-object-store") is not None


@pytest.mark.parametrize("ca_source", ["", "certificates", "existingConfigMap"])
def test_rr21_ca_only_in_api_worker_and_bootstrap(ca_values, ca_source):
    with_ca = bool(ca_source)
    if not with_ca:
        del ca_values["caCertificates"]
    elif ca_source == "existingConfigMap":
        ca_values["caCertificates"] = {"existingConfigMap": "private-ca"}
    documents = render(ca_values)
    for document in workloads(documents):
        expected = with_ca and component_of(document) in {"api", "worker", "bootstrap"}
        container = main_container(document)
        assert (
            env_value(container, "INFRAHUB_SYNC_CA_DIRECTORY") is not None
        ) == expected
        mounts = {mount["mountPath"] for mount in container.get("volumeMounts", [])}
        assert ("/etc/infrahub-sync/ca" in mounts) == expected


def test_no_service_name_gives_prefect_a_setting(valid_values):
    """Kubernetes adds `<SERVICE NAME>_*` variables, and Prefect reads `PREFECT_*` ones."""
    for document in render(valid_values):
        if document["kind"] == "Service":
            assert not document["metadata"]["name"].startswith("prefect")


def test_rr22_unset_optional_settings_are_absent(valid_values):
    valid_values["s3"] = {"prefix": "", "region": ""}
    documents = render(valid_values)
    for document in workloads(documents):
        for container in containers(document):
            names = {entry["name"] for entry in container.get("env", [])}
            assert not names & {
                "INFRAHUB_SYNC_PREFECT_UI_URL",
                "INFRAHUB_SYNC_S3_PREFIX",
                "INFRAHUB_SYNC_S3_REGION",
            }
            for entry in container.get("env", []):
                if "value" in entry:
                    assert entry["value"] != "", entry["name"]


def test_rr22_session_idle_seconds_is_passed_when_set(valid_values):
    container = main_container(workload(render(valid_values), "api"))
    assert env_value(container, "INFRAHUB_SYNC_SESSION_IDLE_SECONDS") is None
    valid_values["settings"] = {"sessionIdleSeconds": 3600}
    container = main_container(workload(render(valid_values), "api"))
    assert env_value(container, "INFRAHUB_SYNC_SESSION_IDLE_SECONDS")["value"] == "3600"


@pytest.mark.parametrize("value", [59, "abc", "3600.5", -60])
def test_bad_session_idle_seconds_is_refused(existing_secret_values, value):
    existing_secret_values["settings"] = {"sessionIdleSeconds": value}
    error = render(existing_secret_values, expect_failure=True)
    assert "settings.sessionIdleSeconds must be a whole number of at least 60" in error


def test_rr22_prefect_ui_url_is_passed_when_set(valid_values):
    valid_values["settings"] = {"prefectUiUrl": "https://prefect.example.com"}
    container = main_container(workload(render(valid_values), "api"))
    assert (
        env_value(container, "INFRAHUB_SYNC_PREFECT_UI_URL")["value"]
        == "https://prefect.example.com"
    )


# The Prefect server dependency has no value for `enableServiceLinks`.
@pytest.mark.parametrize("component", [*OWN_SYNC_COMPONENTS, "postgresql", "object-store"])
def test_rr23_no_service_links(valid_values, component):
    assert (
        pod_spec(workload(render(valid_values), component))["enableServiceLinks"]
        is False
    )


@pytest.mark.parametrize(
    ("component", "strategy"),
    [("api", "RollingUpdate"), ("worker", "RollingUpdate"), ("prefect-server", "Recreate")],
)
def test_rr24_update_strategies(valid_values, component, strategy):
    spec = workload(render(valid_values), component)["spec"]
    # `updateStrategy` is the field of a StatefulSet, `strategy` the one of a Deployment.
    assert (spec.get("strategy") or spec["updateStrategy"])["type"] == strategy


def test_rr25_postgresql_reads_only_the_administrator_password(valid_values):
    statefulset = workload(render(valid_values), "postgresql")
    container = main_container(statefulset)
    assert secret_keys(statefulset) == {"INFRAHUB_SYNC_POSTGRES_ADMIN_PASSWORD"}
    assert env_value(container, "POSTGRES_USER")["value"] == "postgres"
    # A subdirectory of the mount, because a new volume can hold `lost+found`.
    assert env_value(container, "PGDATA")["value"].startswith("/var/lib/postgresql/data/")
    # The Alpine image runs PostgreSQL as uid 70, which the dependency's default (999) is not.
    assert container["securityContext"]["runAsUser"] == 70
    assert pod_spec(statefulset)["securityContext"]["fsGroup"] == 70


@pytest.mark.parametrize("postgresql", [True, False])
def test_rr26_referenced_variables_are_defined_earlier(
    existing_secret_values, postgresql
):
    if not postgresql:
        use_external_postgresql(existing_secret_values, "infrahub-sync")
    references = 0
    for document in workloads(render(existing_secret_values)):
        for container in containers(document):
            defined: set[str] = set()
            for entry in container.get("env", []):
                for name in REFERENCE.findall(str(entry.get("value", ""))):
                    references += 1
                    assert name in defined, (
                        f"{component_of(document)}/{container['name']}: {entry['name']} uses {name}"
                    )
                defined.add(entry["name"])
    assert references > 0 or not postgresql


# External PostgreSQL and object store (RR-30 to RR-32)

EXTERNAL_ENDPOINT = "https://s3.example.com"
DATABASE_URL_KEYS = {
    "INFRAHUB_SYNC_DATABASE_URL",
    "INFRAHUB_SYNC_PREFECT_DATABASE_URL",
}
POSTGRESQL_PASSWORD_KEYS = {
    "INFRAHUB_SYNC_POSTGRES_ADMIN_PASSWORD",
    "INFRAHUB_SYNC_PRODUCT_PASSWORD",
    "INFRAHUB_SYNC_PREFECT_PASSWORD",
}


@pytest.fixture
def external_postgresql_values(valid_values) -> dict:
    """Valid values for an external PostgreSQL: the two connection strings, no passwords."""
    credentials = valid_values["credentials"]
    for key in ("postgresAdminPassword", "productPassword", "prefectPassword"):
        del credentials[key]
    credentials["databaseUrl"] = (
        f"postgresql://sync:{TEST_CREDENTIAL}@db.example.com/sync"
    )
    credentials["prefectDatabaseUrl"] = (
        f"postgresql+asyncpg://prefect:{TEST_CREDENTIAL}@db.example.com/prefect"
    )
    use_external_postgresql(valid_values, CREATED_SECRET)
    return valid_values


def documents_of(documents: list[dict], component: str) -> list[dict]:
    """Return every document labelled with this component."""
    return [
        document
        for document in documents
        if component_of(document) == component
    ]


def test_rr30_external_postgresql_renders_no_postgresql(external_postgresql_values):
    documents = render(external_postgresql_values)
    assert documents_of(documents, "postgresql") == []
    assert not any(
        "postgresql" in document["metadata"]["name"] for document in documents
    )
    secret = find(documents, "Secret", CREATED_SECRET)
    assert DATABASE_URL_KEYS <= set(secret["data"])
    assert not POSTGRESQL_PASSWORD_KEYS & set(secret["data"])


@pytest.mark.parametrize("existing_secret", [False, True])
def test_rr30_connection_strings_come_from_the_secret(
    external_postgresql_values, existing_secret
):
    if existing_secret:
        external_postgresql_values["credentials"] = {}
        external_postgresql_values["global"] = {"infrahubSync": {"existingSecret": "infrahub-sync"}}
        use_external_postgresql(external_postgresql_values, "infrahub-sync")
    documents = render(external_postgresql_values)
    secret_name = "infrahub-sync" if existing_secret else CREATED_SECRET
    for component in ("api", "worker", "bootstrap"):
        container = main_container(workload(documents, component))
        reference = env_value(container, "INFRAHUB_SYNC_DATABASE_URL")["valueFrom"][
            "secretKeyRef"
        ]
        assert reference == {"name": secret_name, "key": "INFRAHUB_SYNC_DATABASE_URL"}
    prefect = main_container(workload(documents, "prefect-server"))
    reference = env_value(prefect, "PREFECT_SERVER_DATABASE_CONNECTION_URL")[
        "valueFrom"
    ]["secretKeyRef"]
    assert reference == {
        "name": secret_name,
        "key": "INFRAHUB_SYNC_PREFECT_DATABASE_URL",
    }
    # An external PostgreSQL needs no such key, so the reference must not stop the pod.
    password = env_value(prefect, "PGPASSWORD")["valueFrom"]["secretKeyRef"]
    assert password["optional"] is True
    for document in workloads(documents):
        if component_of(document) != "prefect-server":
            assert not secret_keys(document) & POSTGRESQL_PASSWORD_KEYS, component_of(document)
        assert not POSTGRESQL_IMAGE_INIT_CONTAINERS & {
            container["name"] for container in init_containers(document)
        }


def test_external_postgresql_without_the_prefect_connection_is_refused(existing_secret_values):
    """Without this refusal, the Prefect server would look for a PostgreSQL that is not there."""
    existing_secret_values["postgresql"] = {"enabled": False}
    error = render(existing_secret_values, expect_failure=True)
    assert "prefect-server.externalDatabase.connectionString to an empty value" in error
    assert 'prefect-server.externalDatabase.existingSecret to "infrahub-sync"' in error
    assert "INFRAHUB_SYNC_PREFECT_DATABASE_URL" in error


@pytest.mark.parametrize(
    ("addressing_style", "expected"),
    [("", None), ("path", "path"), ("virtual", "virtual")],
)
def test_rr31_external_object_store_uses_the_values_given(
    existing_secret_values, addressing_style, expected
):
    existing_secret_values["objectStore"] = {"enabled": False}
    existing_secret_values["s3"] = {
        "endpointUrl": EXTERNAL_ENDPOINT,
        "addressingStyle": addressing_style,
    }
    documents = render(existing_secret_values)
    assert documents_of(documents, "object-store") == []
    assert not any(
        "object-store" in document["metadata"]["name"] for document in documents
    )
    for component in ("api", "worker", "bootstrap"):
        container = main_container(workload(documents, component))
        assert env_value(container, "INFRAHUB_SYNC_S3_ENDPOINT_URL")["value"] == (
            EXTERNAL_ENDPOINT
        )
        style = env_value(container, "INFRAHUB_SYNC_S3_ADDRESSING_STYLE")
        assert (style and style["value"]) == expected


def test_rr32_both_external_claim_no_volume(existing_secret_values):
    use_external_postgresql(existing_secret_values, "infrahub-sync")
    existing_secret_values["objectStore"] = {"enabled": False}
    existing_secret_values["s3"] = {"endpointUrl": EXTERNAL_ENDPOINT}
    documents = render(existing_secret_values)
    assert {component_of(document) for document in workloads(documents)} == set(
        SYNC_COMPONENTS
    )
    for document in workloads(documents):
        assert not document["spec"].get("volumeClaimTemplates"), component_of(document)
    assert all(document["kind"] != "PersistentVolumeClaim" for document in documents)


def test_rr42_external_object_store_without_endpoint_is_refused(existing_secret_values):
    existing_secret_values["objectStore"] = {"enabled": False}
    error = render(existing_secret_values, expect_failure=True)
    assert "s3.endpointUrl" in error
    assert "objectStore.enabled" in error


@pytest.mark.parametrize("value", ["databaseUrl", "prefectDatabaseUrl"])
def test_rr44_external_postgresql_without_connection_string_is_refused(
    external_postgresql_values, value
):
    del external_postgresql_values["credentials"][value]
    error = render(external_postgresql_values, expect_failure=True)
    assert f"credentials.{value}" in error
    assert "postgresql.enabled" in error


def test_manifest_field_types(valid_values):
    """Stand-in for a schema check: env values are strings and ports are integers."""
    documents = render(valid_values)
    for document in workloads(documents):
        for container in containers(document):
            for entry in container.get("env", []):
                assert isinstance(entry.get("value", ""), str), entry["name"]
            for port in container.get("ports", []):
                assert isinstance(port["containerPort"], int)
    for document in documents:
        if document["kind"] == "Service":
            for port in document["spec"].get("ports", []):
                assert isinstance(port["port"], int)


def test_notes_hold_no_credential(valid_values):
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
        yaml.safe_dump(valid_values, handle)
        values_file = Path(handle.name)
    try:
        result = subprocess.run(
            [
                "helm",
                "install",
                "sync",
                str(CHART),
                "-f",
                str(values_file),
                "--dry-run=client",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        values_file.unlink()
    assert result.returncode == 0, result.stderr
    notes = result.stdout.split("NOTES:", 1)[1]
    assert "port-forward service/sync-infrahub-sync-api" in notes
    assert "infrahub-sync whoami" in notes
    assert "kubectl" in notes and "wait --for=condition=complete" in notes
    assert TEST_CREDENTIAL not in notes
    assert '"enableServiceLinks":false' in notes
    # The token is read without echo, not typed into a command that the shell history keeps.
    assert "read -rs INFRAHUB_SYNC_API_TOKEN && export INFRAHUB_SYNC_API_TOKEN" in notes
    assert "<your API token>" not in notes
    # The Job wait matches the `--timeout 10m` of the documented `helm install`.
    assert "--timeout=10m job -l" in notes
    assert base64.b64encode(TEST_CREDENTIAL.encode()).decode() not in notes


def test_postgresql_wait_names_a_role(valid_values):
    """The Sync pod's uid has no passwd entry in the PostgreSQL image, so pg_isready needs -U."""
    wait = init_container(workload(render(valid_values), "bootstrap"), "wait-for-postgresql")
    assert '-U "$role"' in wait["command"][2]
    assert wait["command"][-1] == "postgres"


# Bootstrap Job name (RR-34)


def bootstrap_job_name(values: dict, extra_args: tuple[str, ...] = ()) -> str:
    """Return the name of the bootstrap Job that the chart renders for `values`."""
    return workload(render(values, extra_args=extra_args), "bootstrap")["metadata"][
        "name"
    ]


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("image", "tag"), "9.9.9"),
        (("s3", "prefix"), "another-prefix"),
        (("s3", "bucket"), "another-bucket"),
        (("settings", "workPool"), "another-pool"),
        (("credentials", "s3SecretKey"), "another-" * 3),
        (("credentials", "postgresAdminPassword"), "another-" * 3),
    ],
    ids=[
        "image.tag",
        "s3.prefix",
        "s3.bucket",
        "settings.workPool",
        "credentials.s3SecretKey",
        "credentials.postgresAdminPassword",
    ],
)
def test_rr34_job_name_changes_with_what_the_bootstrap_reads(valid_values, path, value):
    before = bootstrap_job_name(valid_values)
    changed = json.loads(json.dumps(valid_values))
    changed.setdefault(path[0], {})[path[1]] = value
    if path == ("image", "tag"):
        set_sync_image(changed, default_values()["image"]["repository"], value)
    after = bootstrap_job_name(changed)
    assert re.fullmatch(rf"{FULLNAME}-bootstrap-[0-9a-f]{{8}}", after)
    assert after != before


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("api", "resources"), {"requests": {"cpu": "250m", "memory": "256Mi"}}),
        (("settings", "runAdmissionTtlSeconds"), 301),
    ],
    ids=["api.resources", "settings.runAdmissionTtlSeconds"],
)
def test_rr34_job_name_ignores_what_the_bootstrap_does_not_read(
    valid_values, path, value
):
    before = bootstrap_job_name(valid_values)
    changed = json.loads(json.dumps(valid_values))
    changed.setdefault(path[0], {})[path[1]] = value
    assert bootstrap_job_name(changed) == before


def test_rr34_job_name_ignores_the_release_revision(valid_values):
    """`helm template` has no flag that sets the revision, so the test checks both halves.

    No template reads `.Release.Revision`, and a render as an upgrade (`--is-upgrade`, which
    is what a later revision is) gives the same name as a render as an install.
    """
    templates = [path for path in (CHART / "templates").rglob("*") if path.is_file()]
    assert CHART / "templates" / "bootstrap-job.yaml" in templates
    for template in templates:
        assert ".Release.Revision" not in template.read_text(), template.name
    assert bootstrap_job_name(valid_values, ("--is-upgrade",)) == bootstrap_job_name(
        valid_values
    )


# Routes to the Sync API (User Story 4)

ROUTE_KINDS = {"Ingress", "Gateway", "HTTPRoute"}
API_SERVICE = f"{FULLNAME}-api"


def api_service_port(documents: list[dict]) -> int:
    """Return the port of the rendered Sync API Service."""
    service = find(documents, "Service", API_SERVICE)
    assert service is not None
    return service["spec"]["ports"][0]["port"]


def ingress_backends(ingress: dict) -> set[tuple[str, int]]:
    """Return every (Service name, port) that the Ingress routes to."""
    backends = set()
    for rule in ingress["spec"]["rules"]:
        for path in rule["http"]["paths"]:
            service = path["backend"]["service"]
            backends.add((service["name"], service["port"]["number"]))
    return backends


def route_backends(route: dict) -> set[tuple[str, int]]:
    """Return every (Service name, port) that the HTTPRoute routes to."""
    return {
        (backend["name"], backend["port"])
        for rule in route["spec"]["rules"]
        for backend in rule["backendRefs"]
    }


def of_kind(documents: list[dict], kind: str) -> list[dict]:
    """Return every document of this kind."""
    return [document for document in documents if document["kind"] == kind]


def test_rr18_services_are_cluster_ip_and_no_route_by_default(valid_values):
    documents = render(valid_values)
    services = of_kind(documents, "Service")
    assert services
    assert {service["spec"].get("type") for service in services} == {"ClusterIP"}
    assert [d["kind"] for d in documents if d["kind"] in ROUTE_KINDS] == []


@pytest.mark.parametrize("api_port", [None, 9000])
def test_rr33_ingress_routes_only_to_the_api(valid_values, api_port):
    valid_values["ingress"] = {
        "enabled": True,
        "hostname": "sync.example.com",
        "extraHosts": [{"hostname": "sync.example.org", "path": "/sync"}],
    }
    if api_port is not None:
        valid_values["api"] = {"service": {"port": api_port}}
    documents = render(valid_values)
    ingresses = of_kind(documents, "Ingress")
    assert len(ingresses) == 1
    expected = {(API_SERVICE, api_service_port(documents))}
    assert ingress_backends(ingresses[0]) == expected
    assert of_kind(documents, "HTTPRoute") == []
    assert of_kind(documents, "Gateway") == []


@pytest.mark.parametrize("api_port", [None, 9000])
def test_rr33_httproute_routes_only_to_the_api(valid_values, api_port):
    valid_values["gatewayApi"] = {
        "enabled": True,
        "httpRoute": {"parentRefs": [{"name": "shared-gateway", "namespace": "net"}]},
    }
    if api_port is not None:
        valid_values["api"] = {"service": {"port": api_port}}
    documents = render(valid_values)
    routes = of_kind(documents, "HTTPRoute")
    assert len(routes) == 1
    assert route_backends(routes[0]) == {(API_SERVICE, api_service_port(documents))}
    assert routes[0]["spec"]["parentRefs"] == [
        {"name": "shared-gateway", "namespace": "net"}
    ]
    assert routes[0]["spec"]["rules"][0]["matches"][0]["path"]["value"] == "/"
    assert of_kind(documents, "Gateway") == []
    assert of_kind(documents, "Ingress") == []


def test_rr33_created_gateway_is_the_route_parent(valid_values):
    valid_values["gatewayApi"] = {
        "enabled": True,
        "gateway": {
            "enabled": True,
            "className": "example",
            "listeners": [{"name": "http", "port": 80, "protocol": "HTTP"}],
        },
    }
    documents = render(valid_values)
    gateways = of_kind(documents, "Gateway")
    routes = of_kind(documents, "HTTPRoute")
    assert len(gateways) == 1
    assert len(routes) == 1
    assert gateways[0]["spec"]["gatewayClassName"] == "example"
    assert routes[0]["spec"]["parentRefs"] == [
        {"name": gateways[0]["metadata"]["name"]}
    ]
    assert route_backends(routes[0]) == {(API_SERVICE, api_service_port(documents))}


@pytest.mark.parametrize(
    ("values", "names"),
    [
        (
            {
                "ingress": {"enabled": True},
                "gatewayApi": {
                    "enabled": True,
                    "httpRoute": {"parentRefs": [{"name": "shared-gateway"}]},
                },
            },
            ("ingress.enabled", "gatewayApi.enabled"),
        ),
        ({"gatewayApi": {"enabled": True}}, ("gatewayApi.httpRoute.parentRefs",)),
        (
            {"gatewayApi": {"enabled": True, "gateway": {"enabled": True}}},
            ("gatewayApi.gateway.className",),
        ),
        (
            {
                "gatewayApi": {
                    "enabled": True,
                    "gateway": {"enabled": True, "className": "example"},
                }
            },
            ("gatewayApi.gateway.listeners",),
        ),
    ],
    ids=[
        "ingress-and-gateway-api",
        "no-parent",
        "gateway-without-class",
        "gateway-without-listeners",
    ],
)
def test_bad_route_values_are_refused(existing_secret_values, values, names):
    existing_secret_values.update(values)
    error = render(existing_secret_values, expect_failure=True)
    for name in names:
        assert name in error


def container_env(document):
    return {
        entry["name"]: entry.get("value")
        for container in containers(document)
        for entry in container.get("env", [])
    }


def adapter_volume(document):
    return next(
        volume
        for volume in pod_spec(document)["volumes"]
        if volume["name"] == "adapter-unpack"
    )


def test_adapter_volumes_allow_compiled_code(valid_values):
    documents = render(valid_values)
    api = workload(documents, "api")
    worker = workload(documents, "worker")
    # Neither is memory-backed: a tmpfs is mounted noexec by the runtime of some clusters.
    assert adapter_volume(api) == {"name": "adapter-unpack", "emptyDir": {"sizeLimit": "512Mi"}}
    assert adapter_volume(worker) == {"name": "adapter-unpack", "emptyDir": {}}
    assert container_env(worker)["INFRAHUB_SYNC_ADAPTER_UNPACK_DIR"] == "/var/lib/infrahub-sync-unpack"
    assert "INFRAHUB_SYNC_ADAPTER_UNPACK_DIR" not in container_env(api)
    assert all(document["kind"] != "PersistentVolumeClaim" for document in documents)


def test_worker_adapter_volume_can_be_a_claim(valid_values):
    valid_values["worker"] = {
        "adapters": {"persistence": {"enabled": True, "size": "8Gi", "storageClass": "fast"}}
    }
    worker = workload(render(valid_values), "worker")
    [claim] = worker["spec"]["volumeClaimTemplates"]
    assert claim["spec"]["accessModes"] == ["ReadWriteOnce"]
    assert claim["spec"]["storageClassName"] == "fast"
    assert claim["spec"]["resources"]["requests"]["storage"] == "8Gi"
    # The claim replaces the `emptyDir`: the container mounts the volume of the claim's name.
    assert all(v["name"] != claim["metadata"]["name"] for v in pod_spec(worker)["volumes"])
    mounts = {m["name"]: m["mountPath"] for m in main_container(worker)["volumeMounts"]}
    assert mounts[claim["metadata"]["name"]] == "/var/lib/infrahub-sync-unpack"


def test_api_settings_default_to_the_sync_defaults(valid_values):
    env = container_env(workload(render(valid_values), "api"))
    assert env["INFRAHUB_SYNC_AUTOMATIC_RESUME"] == "false"
    assert env["INFRAHUB_SYNC_HEALTH_CHECK_TIMEOUT"] == "3"
    assert env["INFRAHUB_SYNC_HEALTH_MIN_WORKERS"] == "1"
    for component in ("api", "worker"):
        env = container_env(workload(render(valid_values), component))
        assert not {"HTTP_PROXY", "INFRAHUB_SYNC_RUNTIME_INDEX_URL"} & set(env)


def test_runtime_indexes_netrc_and_proxy_reach_the_api_and_the_worker(valid_values):
    valid_values["runtime"] = {
        "indexUrl": "https://pypi.example.com/simple/",
        "extraIndexUrls": ["https://a.example.com/simple/", "https://b.example.com/simple/"],
        "netrcSecret": {"name": "index-netrc", "key": "netrc"},
    }
    valid_values["proxy"] = {"httpsProxy": "http://proxy:3128", "noProxy": "git.example.com"}
    documents = render(valid_values)
    for component in ("api", "worker"):
        document = workload(documents, component)
        env = container_env(document)
        assert env["INFRAHUB_SYNC_RUNTIME_INDEX_URL"] == "https://pypi.example.com/simple/"
        assert env["INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS"] == (
            "https://a.example.com/simple/ https://b.example.com/simple/"
        )
        assert env["INFRAHUB_SYNC_RUNTIME_NETRC_FILE"] == "/etc/infrahub-sync/netrc/netrc"
        assert env["HTTPS_PROXY"] == env["https_proxy"] == "http://proxy:3128"
        assert env["HTTP_PROXY"] == env["http_proxy"] == ""
        assert env["NO_PROXY"] == env["no_proxy"]
        no_proxy = env["NO_PROXY"].split(",")
        assert no_proxy[0] == "git.example.com"
        assert {f"{FULLNAME}-api", "sync-postgresql", "localhost"} <= set(no_proxy)
        assert {"name": "runtime-netrc", "secret": {"secretName": "index-netrc", "defaultMode": 0o440}} in pod_spec(document)["volumes"]
    # The bootstrap Job and the Prefect server install no adapter.
    for component in ("bootstrap", "prefect-server"):
        assert "INFRAHUB_SYNC_RUNTIME_INDEX_URL" not in container_env(workload(documents, component))
