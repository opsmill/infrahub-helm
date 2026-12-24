# Chart e2e tests

End-to-end tests that deploy each chart in `charts/` into a throwaway
[vcluster](https://www.vcluster.com/) and exercise it with `pytest`.

Each chart has its own test module + marker, so CI can run only the job whose
chart changed (see `.github/workflows/ci.yml`):

| Chart                    | Marker          | What it checks |
|--------------------------|-----------------|----------------|
| `infrahub`               | `infrahub`      | Deploys the community chart; a `BuiltinTag` round-trips through the Infrahub SDK. |
| `infrahub-enterprise`    | `enterprise`    | Same SDK check against the enterprise chart, plus license validation and environment propagation in rendered manifests. |
| `infrahub-backup`        | `backup`        | Seeds a tag, runs the backup Job to an S3 bucket served by Garage, deletes the tag, runs the restore Job, asserts the tag is back. The Jobs reach Garage over HTTPS with a certificate issued by a private CA that the test generates, and trust it through `extraEnv`, `extraVolumes` and `extraVolumeMounts`. A restore without these values must fail certificate verification. `test_infrahub_backup_external_neo4j.py` deploys Infrahub with `neo4j.enabled=false`, pointed at a Neo4j Enterprise server in the `neo4j-external` namespace. That server is installed from the Neo4j chart that the `infrahub` chart pins, so it runs the Neo4j version that Infrahub deploys. The backup Job must capture that database with the tools in its own container and create no Job and no Secret. The restore Job, with `externalDatabase.allowRestore`, must bring back the data from before the backup. |
| `infrahub-observability` | `observability` | Deploys Infrahub + the stack together (tracing → Tempo, Alloy scraping Infrahub), drives API traffic, then asserts via Grafana that Infrahub metrics (Prometheus) and Infrahub traces (Tempo) are queryable. |
| `infrahub-mcp`           | `mcp`           | Deploys Infrahub with the MCP sub-chart behind a shared ingress and drives it over the streamable-HTTP transport. |

Charts are installed from the local `charts/` directory (cross-chart
dependencies are rewritten to local `file://` paths), so the tests reflect the
working tree rather than the published OCI charts.

## Requirements

- `vcluster`, `helm`, `kubectl`, Docker
- [`uv`](https://docs.astral.sh/uv/) (manages the Python environment)
- `yq` + `jq` (only for the observability test — it syncs Grafana provisioning
  from upstream via `scripts/sync-upstream.sh`)

All images and charts are pulled anonymously from `registry.opsmill.io`, so no
registry credentials are required.

## Running

```bash
uv run pytest -v -m infrahub        tests/e2e   # one chart
uv run pytest -v -m observability   tests/e2e
uv run pytest -v                    tests/e2e   # everything
```

Deployment tests create and tear down their own vcluster. On failure the suite dumps
pod status and recent container logs for every namespace it deployed into.

Run the license rendering tests without Docker, kubectl or a vcluster:

```bash
uv run pytest -v tests/e2e/test_license_agreement.py
```

These tests use Helm and the local charts with their dependencies downloaded.
They check empty and unquoted license values, conflicting Infrahub settings
in any letter case, duplicate environment entries and propagation to the
server and task worker. They verify that only the optional migration Job
receives the agreement on upgrade and that Helm rejects conflicting Neo4j
license overrides only for the bundled database.
The `enterprise` marker includes them in the existing Enterprise CI job.

Modules marked `manual` are never collected by CI (which selects chart markers)
and are run on demand by path:

```bash
uv run pytest -v -m manual tests/e2e/test_tracing_optout.py                  # tracing env opt-out
uv run pytest -v -m manual tests/e2e/test_infrahub_enterprise_openshift.py   # OpenShift overlay
uv run pytest -v -s -m manual tests/e2e/test_infrahub_upstream_playwright.py # upstream UI suite
uv run pytest -v -m manual tests/e2e/test_git_custom_ca.py                   # git behind a private CA
```

`test_tracing_optout.py` checks that enabling `infrahub-observability` for only
the Prefect exporter injects no `INFRAHUB_TRACE_*` env vars, while the
bundled-Tempo and external-collector paths still do. Only rendered objects are
inspected, so it needs no running pods.

`test_infrahub_upstream_playwright.py` runs [Infrahub's own pytest-playwright
suite](https://github.com/opsmill/infrahub/tree/stable/tests/e2e) against a
Helm-deployed Infrahub Enterprise instead of the testcontainers stack it boots
by default, on the OpenShift overlay's configuration. It clones the upstream
repository into `.cache/upstream-infrahub`, installs its environment and a
Chromium build, and points it at the deployment with `INFRAHUB_ADDRESS`; the
chart's demo-data Job supplies the dataset the suite's own fixtures would
otherwise load. `INFRAHUB_E2E_REF` picks the upstream ref — it defaults to
`infrahub-v<appVersion>`, the release the chart deploys, since the suite tracks
the UI and `stable` runs ahead of the released image between releases.
`INFRAHUB_E2E_SRC` reuses an existing prepared checkout and `INFRAHUB_E2E_TESTS`
narrows the run to a subset. It needs `uv` and enough disk for the checkout and
browser.

`test_git_custom_ca.py` checks that Infrahub imports a git repository served
over HTTPS by a private CA, using the Helm form of the
[Trust a private CA](https://docs.infrahub.app/deploy-manage/install-configure/production-deployment/private-ca)
guide: the bundle mounted through `extraVolumes`/`extraVolumeMounts` and
`INFRAHUB_TLS_CA_BUNDLE`. A second repository behind a CA that is *not* in the
bundle must be rejected. Last, it runs a `helm upgrade` with `upgrade.enabled`,
which only passes when the upgrade job gets the server's `extraVolumes` too
([#97](https://github.com/opsmill/infrahub-helm/pull/97)).

`test_git_custom_ca.py` needs an Infrahub image carrying
[opsmill/infrahub#10487](https://github.com/opsmill/infrahub/pull/10487), which
no released `appVersion` points at. The fixture builds one with
`scripts/build-infrahub-image.sh` and imports it into the vcluster:

```bash
# clones opsmill/infrahub itself
uv run pytest -v -m manual tests/e2e/test_git_custom_ca.py

# reuse a local checkout instead of cloning (the ref only has to be fetched)
INFRAHUB_SOURCE_DIR=~/code/infrahub uv run pytest -v -m manual tests/e2e/test_git_custom_ca.py

# skip the build and use an image that already exists locally
INFRAHUB_CUSTOM_IMAGE=registry.opsmill.io/opsmill/infrahub:pr-10487 \
  uv run pytest -v -m manual tests/e2e/test_git_custom_ca.py
```

The script overlays the ref's `backend/` on a released image rather than
rebuilding from `development/Dockerfile`, so it takes seconds; it refuses to
build when the ref's `uv.lock` differs from the base image's. Run it directly to
build an image for another ref:

```bash
./scripts/build-infrahub-image.sh --help
./scripts/build-infrahub-image.sh --ref my-branch --tag my-tag
```

## HA stack of the documentation

```bash
uv run pytest -v -s -m "ha and not ha_upgrade" tests/e2e
NEO4J_DOCKER_IMAGE=neo4j:2026.10.1-enterprise uv run pytest -v -s -m "ha and not ha_upgrade" tests/e2e
```

The `ha` marker creates three Kubernetes nodes (one control plane, two workers)
with vcluster's Docker driver, and deploys the stack of the
[high availability guide](https://docs.infrahub.app/deploy-manage/install-configure/production-deployment/high-availability)
in the `infrahub-ha` namespace:

| Service | Release and chart | Values |
|---------|-------------------|--------|
| Neo4j | `neo4j-ha-1` to `neo4j-ha-3`, the Neo4j chart that `charts/infrahub/Chart.yaml` pins | `neo4j-ha-values.yaml` |
| Valkey with Sentinel, 3 Valkey and 3 Sentinel pods | `cache`, the Valkey chart that `charts/infrahub/Chart.yaml` pins | `valkey-ha-values.yaml` |
| MinIO in distributed mode, 3 nodes | `objectstore`, Bitnami `minio` 15.0.5 | `minio-ha-values.yaml` |
| PostgreSQL of the task manager, 3 instances | `cnpg`, `cloudnative-pg` 0.23.2, and a `Cluster` | `taskmanagerdb.yaml` |
| Infrahub Enterprise | `infrahub-ha`, the local chart with the small preset | `infrahub-ha-values.yaml` |

`minio-ha-values.yaml` and `taskmanagerdb.yaml` are copies of the files in
`development/k8s/` of opsmill/infrahub, which the guide shows; keep them
identical. `taskmanagerdb.yaml` only drops the namespace of the guide,
`infrahub`, so that it applies to `infrahub-ha`.

The guide installs Redis with Sentinel from the Bitnami chart. The test installs
Valkey with Sentinel instead, from the chart that the `infrahub` chart bundles,
with the topology of the guide: a master and two replicas on distinct nodes.
`valkey-ha-values.yaml` lists the settings. The Valkey chart runs the three
Sentinels in pods of their own, and always protects them with a password, so
Infrahub, Prefect messaging and Docket log in to Sentinel as the user
`sentinel` with that password (`sentinel_username` and `sentinel_password` in
their URLs).

`infrahub-ha-values.yaml` follows the guide's `infrahub-values.yaml`, with the
differences listed at its top: the URLs name the Sentinel Service of Valkey,
`cache-valkey-sentinel`, the message bus runs on Valkey with the redis driver
(`INFRAHUB_BROKER_URL`), because this chart has no RabbitMQ, and the Neo4j
members are those of the test. The guide still installs RabbitMQ for the message
bus. Infrahub runs 3 API servers, 3 task workers and 3 Prefect servers, each on
a distinct node.

Each Neo4j member uses a 2 GiB persistent volume and requests 500m CPU and 2 GiB
of memory. On a machine with 8 CPUs and 16 GiB of memory, the three Kubernetes
nodes used about 10 GiB of memory and the run took about 9 minutes. The CI job
uses `huge-runners`. This is a functional topology with small memory settings,
not a performance baseline.

The setup waits until Neo4j reports three online primaries and one writer,
Sentinel names a master with two replicas, and CloudNativePG reports a healthy
cluster with three ready instances. Helm waits for the MinIO job that creates
the `infrahub-data` bucket.

`test_infrahub_ha.py` runs these tests, in this order. Each failover test ends
once the stack has recovered, so the next one starts from a healthy deployment.

- Placement: the three Neo4j members and the three pods of each other
  replicated service run on distinct nodes. The guide keeps the preferred
  anti-affinity of CloudNativePG, so the test only counts the three PostgreSQL
  instances.
- `test_api_servers_share_object_storage` stores an object through the storage
  API of Infrahub and reads it through each API server pod.
- `test_neo4j_writer_loss_and_recovery`, described below.
- `test_valkey_master_loss_and_recovery` deletes the pod of the Valkey master,
  the way the guide validates a Redis Sentinel failover. The pre-stop hook of the
  chart asks Sentinel to fail over before the pod stops. The test waits for the
  Sentinels to name another master, then creates a branch, which takes a lock,
  runs a Prefect flow and stores its result in Valkey, and writes and reads a
  tag. After the pod returns, it checks that the former master replicates from
  the new one. Last, it checks that no pod of the API servers, the task workers
  or Prefect was replaced or restarted, as the guide states.
- `test_postgresql_primary_loss_and_recovery` writes a marker row in the
  `postgres` database and waits for it on every instance, then deletes the pod
  of the primary with a grace period of one second, which stops PostgreSQL
  almost at once. With a graceful delete, CloudNativePG runs a smart shutdown
  first: the primary refuses new connections and waits for the open sessions to
  end. They did not end in this deployment, so the failover started only after
  `smartShutdownTimeout`, 180 seconds by default. Once CloudNativePG promotes a
  replica, the test creates a branch,
  which Prefect records in its database, writes and reads a tag, and writes a
  second marker through the new primary. After the cluster is healthy again, it
  reads both markers on every instance, including the former primary.
- `test_object_storage_node_loss_and_recovery` stores an object through
  Infrahub, scales the MinIO StatefulSet down to two nodes, and reads that
  object and stores and reads another one while the third node is absent. MinIO
  has no leader, so removing the last node removes a node like any other. After
  the node returns, it reads both objects.

`test_neo4j_writer_loss_and_recovery` creates a branch through Prefect,
round-trips a tag and writes a marker node through the writer. It then reads
the writer again and scales it to zero right away, since leadership can move in
the meantime. It waits for the pod to disappear and for the two surviving
primaries to report a replacement writer, then creates another branch, writes
and reads data, and writes a second marker through the replacement writer while
that member remains absent. Each marker write is retried through the member
that is the writer at that moment. Three primaries require a majority of two;
the chart setting of three is the initial formation minimum. After restoring
the member it checks cluster recovery and both tags, verifies that the new pod
uses the same PVC UID, and directly reads both markers from that member over
Bolt to verify catch-up.

The Neo4j, Valkey and MinIO tests stop a member gracefully, and the PostgreSQL
test stops the primary with a one-second grace period. No test stops a whole
Kubernetes node, simulates a network partition, or stops an API server, a task
worker or a Prefect server.

The database chart version comes from the staged local `infrahub` dependency,
so a chart upgrade PR tests its own pin. `NEO4J_DOCKER_IMAGE` overrides all three
members through `image.customImage`. `PREFECT_DOCKER_IMAGE` overrides the task
manager's image repository and tag. **It must contain Infrahub's custom Prefect
entrypoint** (for example, an Infrahub Enterprise build with the candidate
Prefect dependency); a stock `prefecthq/prefect` image is not compatible with
this chart. `INFRAHUB_DOCKER_IMAGE` overrides the image of the API servers, the
task workers and the task manager. It must start with the registry host, for
example `registry.opsmill.io/opsmill/infrahub-enterprise:dev-1234567`, because the
chart sets the registry, the repository and the tag apart. To test an Infrahub
build, set `INFRAHUB_DOCKER_IMAGE` alone: `PREFECT_DOCKER_IMAGE` gives the task
manager another image. Omit a variable to test the chart's default. The test logs
actual pod images and node placement.

`.github/workflows/ha-e2e.yml` runs on relevant pull requests and exposes
`neo4j_image`, `prefect_image`, `infrahub_image` and `neo4j_upgrade_from_chart`
for a manual run. Its `ha` job runs `test_infrahub_ha.py` on every run. Its
`ha-upgrade` job runs `test_infrahub_ha_upgrade.py`, only when
`neo4j_upgrade_from_chart` is set. An empty input uses chart defaults. The unit
tests of the HA helpers (`tests/unit`) run in the `unit` job of
`.github/workflows/ci.yml`. For candidate comparisons run the same
chart commit once with defaults and once with the candidate image, keeping
Prefect unchanged. Both runs use fresh stores: they do not validate an upgrade
of a persisted store from 2026.05 (the rolling upgrade mode below does). A
candidate image override does not itself validate a different Neo4j chart
version.

Schema changes, proposed-change review/merge, generators, backup/restore,
rolling upgrades other than the Neo4j one below and performance regression are
not covered. These tests must not be used alone to enable automatic dependency
upgrades.

### Rolling Neo4j upgrade

```bash
NEO4J_UPGRADE_FROM_CHART=2026.5.0 uv run pytest -v -s -m ha_upgrade tests/e2e
```

The tests of `test_infrahub_ha_upgrade.py` run only when
`NEO4J_UPGRADE_FROM_CHART` is set, and the workflow input
`neo4j_upgrade_from_chart` sets it. They need a pytest run apart from the other
`ha` tests, because both modules use the `infrahub-ha` namespace and the same
release names: a run that selects both fails on the second deployment. In this
module the three members are installed from that version of the Neo4j chart,
pulled from the repository that `charts/infrahub/Chart.yaml` names, and Infrahub
is installed as usual. `test_neo4j_rolling_upgrade` then upgrades them. The
test writes a tag through Infrahub and a marker node over Bolt, then runs
`helm upgrade` of one member release at a time to the pinned chart, with the
same values. Before each step it picks a member that does not host the writer
of the `neo4j` database, so the writer is upgraded last; it picks again before
every step because the writer can move when a member restarts. After each step
it waits until the member's pod is replaced and ready, then checks three online
primaries and one writer, the member's Neo4j version (`dbms.components()` over a
direct Bolt connection), the markers written so far on that member, and that
Infrahub can still create a branch and write and read a tag. At the end every
member must report the new version, serve every marker and keep the PVC (same
UID) it had before the upgrade, and every tag must still be readable. The log
shows both versions, the upgrade order with the writer at each step, and the
images and restart counts of all pods. The test never restarts the Infrahub
pods; the restart counts show whether they restarted on their own.

Both tests of the module are skipped, before any cluster is created, when both
charts run the same Neo4j version. Setup fails when the pinned chart runs an
older Neo4j than the chart named, or when `NEO4J_DOCKER_IMAGE` is also set, since
that image would run before and after the upgrade. After the upgrade,
`test_neo4j_writer_loss_after_the_upgrade` runs the writer loss and recovery
checks described above on the upgraded cluster. It is skipped when the rolling
upgrade test did not pass in the same run, since the members may then run
different Neo4j versions.

The upgrade runs on a small store, with checks between the steps rather than
traffic during each restart. It does not test a rollback, a Neo4j image that the
chart does not pin, or an upgrade of Infrahub, Prefect or the other services.
