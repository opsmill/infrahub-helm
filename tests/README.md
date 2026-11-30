# Chart e2e tests

End-to-end tests that deploy each chart in `charts/` into a throwaway
[vcluster](https://www.vcluster.com/) and exercise it with `pytest`.

Each chart has its own test module + marker, so CI can run only the job whose
chart changed (see `.github/workflows/ci.yml`):

| Chart                    | Marker          | What it checks |
|--------------------------|-----------------|----------------|
| `infrahub`               | `infrahub`      | Deploys the community chart; a `BuiltinTag` round-trips through the Infrahub SDK. |
| `infrahub-enterprise`    | `enterprise`    | Same SDK check against the enterprise chart. |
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

Each run creates and tears down its own vcluster. On failure the suite dumps
pod status and recent container logs for every namespace it deployed into.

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

## Neo4j HA increment

```bash
uv run pytest -v -s -m "ha and not ha_upgrade" tests/e2e
NEO4J_DOCKER_IMAGE=neo4j:2026.10.1-enterprise uv run pytest -v -s -m "ha and not ha_upgrade" tests/e2e
```

The `ha` marker creates three Kubernetes nodes (one control plane, two workers)
with vcluster's Docker driver. It installs the local Enterprise chart with two
API servers, two task workers, two Prefect servers, and three separate Neo4j
Enterprise releases spread across distinct nodes. Each database member uses a
2 GiB persistent volume and requests 500m CPU / 2 GiB RAM. Allow additional
capacity for Kubernetes, Infrahub, Prefect and the supporting services; the CI
job uses `huge-runners` and has a 60-minute ceiling. This is a functional smoke
topology with small memory settings, not a performance baseline.

The setup waits until Neo4j reports three online primaries and one writer.
`test_infrahub_ha.py` installs the members from the Neo4j chart that
`charts/infrahub/Chart.yaml` pins. Its placement tests check that the three
members and the two replicas of each Infrahub service run on distinct nodes.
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
Bolt to verify catch-up. This tests member loss and recovery; it does not
simulate an abrupt node crash or a network partition.

The database chart version comes from the staged local `infrahub` dependency,
so a chart upgrade PR tests its own pin. `NEO4J_DOCKER_IMAGE` overrides all three
members through `image.customImage`. `PREFECT_DOCKER_IMAGE` overrides the task
manager's image repository and tag. **It must contain Infrahub's custom Prefect
entrypoint** (for example, an Infrahub Enterprise build with the candidate
Prefect dependency); a stock `prefecthq/prefect` image is not compatible with
this chart. `INFRAHUB_DOCKER_IMAGE` overrides the image of the API servers and
task workers. It must start with the registry host, for example
`registry.opsmill.io/opsmill/infrahub-enterprise:dev-1234567`, because the chart
sets the registry, the repository and the tag apart. To test an Infrahub build,
set `INFRAHUB_DOCKER_IMAGE` and `PREFECT_DOCKER_IMAGE` to the same image. Omit a
variable to test the chart's default. The test logs actual pod images and node
placement.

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

This increment leaves Redis, PostgreSQL and RabbitMQ at the existing smoke-test
settings: it is **Neo4j HA coverage, not full-stack HA validation**. Schema
changes, proposed-change review/merge, generators, backup/restore, rolling
upgrades other than the Neo4j one below and performance regression remain
separate increments for INBOX-407. It must not be used alone to enable automatic
dependency upgrades.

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

### Telemetry report of the HA deployment

`test_infrahub_ha_telemetry.py` (markers `ha` and `ha_telemetry`) checks the
anonymous telemetry report that Infrahub sends from the distributed Enterprise
layout above. It was added to check
[opsmill/infrahub#11757](https://github.com/opsmill/infrahub/pull/11757) and is
not meant to be merged. When a run selects it, the whole HA deployment of that run
changes:

- The API servers, the task workers and the Prefect servers run an Infrahub
  Enterprise image that `scripts/build-infrahub-image.sh --enterprise` builds
  from the commit in `tests/helpers/telemetry.py` (`TELEMETRY_REF`) and imports
  into the three nodes. `INFRAHUB_TELEMETRY_REF` picks another ref of
  opsmill/infrahub, `INFRAHUB_SOURCE_DIR` reads it from a local checkout, and
  `INFRAHUB_TELEMETRY_IMAGE` uses an image that exists locally instead.
- Every Infrahub container gets `INFRAHUB_TELEMETRY_OPTOUT=false` and
  `INFRAHUB_TELEMETRY_ENDPOINT` set to a capture service in the namespace, which
  stores each POST body. Before anything is installed, the fixture renders the
  chart and stops unless every container of the image has that endpoint: the
  OpsMill endpoint blocks an IP address for an hour after more than one request
  a minute.
- The API servers are limited to 1.5 CPUs and 3 GiB, the task workers to 2 CPUs
  and 4 GiB, so that the report reads the limits from the cgroup files. The Neo4j
  members keep requests without limits, so the report gives the node's figures.

The test loads the schema of the car-dealership repository of the Infrahub
backend tests, imports that repository from a git server in the namespace, runs
an artifact generation, a generator, a Python and a Jinja2 transform through the
REST API and a proposed change, then runs
`prefect deployment run anonymous_telemetry_send/anonymous_telemetry_send` in a
task-worker pod. It compares the captured report with the pod settings, GraphQL
on `main` and the Prefect API, and prints each comparison as a `TELEMETRY-CHECK`
line and the report as a `TELEMETRY-REPORT` line. `activity_24h` covers the
previous UTC day, so it must be empty on a fresh cluster; the run counts and the
started validators of today are read with `gather_workflow_runs` and
`count_started_validators` of the image inside a task-worker pod.

```bash
uv run pytest -v -s -m "ha and not ha_upgrade" tests/e2e   # all HA tests, telemetry included
uv run pytest -v -s -m ha_telemetry tests/e2e              # only the telemetry test
```
