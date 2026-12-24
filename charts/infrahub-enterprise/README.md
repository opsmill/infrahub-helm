# infrahub-enterprise

A Helm chart to deploy Infrahub Enterprise on Kubernetes

**Homepage:** <https://github.com/opsmill/infrahub-helm>

## Infrahub Configuration

This chart is based off the community Infrahub chart which is used as a dependency.
All chart configuration from the Infrahub chart is available through the `infrahub` top-level key.

The Infrahub configuration is structured as follows:

- The `internal_address` is dynamically set based on the release name, namespace, and cluster domain.
- Database, broker, cache, and other service addresses are set dynamically, referring to the relevant services within the Kubernetes cluster.
- Ports for services like the database and cache are pulled from the `values.yaml` file, ensuring flexibility and ease of configuration changes.

Using environment variables is also possible and recommended to set or override existing configuration values.

It is possible to use Kubernetes secrets to configure credentials required by Infrahub such as the database credentials.
The `envFromExistingSecret` parameter is available to pass environment variables from Kubernetes secrets.

## Message bus

Infrahub runs its message bus on the Valkey that the `infrahub` chart installs for the cache, with the `redis` driver of the message bus. The chart does not install RabbitMQ. The message bus uses database 0 of Valkey, like the cache. The size presets point Prefect messaging at the same Valkey, on databases 1 and 2. In `infrahub.prefect-server.backgroundServices.messaging.redis.host` and `infrahub.prefect-server.backgroundServices.messaging.docket.url`, replace their example host, `example-infrahub-cache`, with the Valkey Service, `<release>-cache`.

The [Message bus section of the `infrahub` chart](https://github.com/opsmill/infrahub-helm/tree/stable/charts/infrahub#message-bus) lists the variables that the chart sets, and the variables to set for your own Redis 7.2 or later. In this chart, the values are under the `infrahub` key, for example `infrahub.valkey.enabled` and `infrahub.infrahubServer.infrahubServer.env`.

## Prerequisites

- Kubernetes 1.12+
- Helm 3.0+
- PV provisioner support in the underlying infrastructure (if persistence is required)

## Installing the Chart

Before you install Infrahub Enterprise, read the Infrahub license agreement at https://opsmill.com/legal. To accept it, set `infrahub.licenseAgreement` to `"eval"` to evaluate Infrahub Enterprise. An organization with a contract with OpsMill sets the value that OpsMill gave it. Helm refuses to install, upgrade or render the chart while the value is empty. Infrahub checks the value itself: the API servers and task workers do not start with a value that Infrahub does not accept. The chart passes the value to the Infrahub API server, the task workers and, when `infrahub.upgrade.enabled` is true, the upgrade job. Set it in the chart values even when you pass other environment variables through `envFromExistingSecrets`: the chart cannot read a Secret to check it.

For bundled Neo4j, review the [Neo4j Enterprise license terms](https://neo4j.com/terms/licensing/). Choose `"eval"` for evaluation or `"yes"` if your organization has a Neo4j Enterprise license. Set `neo4jLicenseAgreement` and `infrahub.neo4j.neo4j.acceptLicenseAgreement` to the same value. If `infrahub.neo4j.enabled` is false, omit both.

Remove `NEO4J_ACCEPT_LICENSE_AGREEMENT` from `infrahub.neo4j.env`. The bundled Neo4j chart already sets it. Helm rejects a conflicting value before installation or upgrade.

Earlier charts supplied `"yes"` by default. On upgrade, `--reuse-values` can carry that value forward. The Enterprise chart requires a separate confirmation so this inherited default alone cannot accept the terms. In a values file, use a YAML anchor to specify your choice once.

```yaml
neo4jLicenseAgreement: &neo4jAgreement "eval"
infrahub:
  licenseAgreement: "eval"
  neo4j:
    neo4j:
      acceptLicenseAgreement: *neo4jAgreement
```

To install the chart with the release name `infrahub`:

```sh
helm install infrahub path/to/infrahub/chart \
  --set infrahub.licenseAgreement=eval \
  --set-string neo4jLicenseAgreement=eval \
  --set-string infrahub.neo4j.neo4j.acceptLicenseAgreement=eval
```

## Upgrading the Chart

For upgrades to Infrahub Enterprise 1.13 or later, check the target configuration **before you run `helm upgrade`, migrate the database or stop any pods**. Helm rejects missing, blank, non-string or conflicting Infrahub values. A typo in a nonempty value or a mounted file can still prevent startup after the migration job runs.

1. Keep the current release running. For each distinct API server and task worker configuration, prepare a temporary container with the target Enterprise image. Use the environment, Secrets, ConfigMaps and mount paths you plan to deploy. Check the file selected by `INFRAHUB_CONFIG` (default `infrahub.toml`). If `agreement` under `[license]` contains a value, it overrides `INFRAHUB_LICENSE_AGREEMENT`.
2. Run `infrahub-enterprise license check` as the command in each container, even if `infrahub.upgrade.enabled` is false. Helm does not run this command. If the command is unavailable or exits with a nonzero code, correct the image or settings and repeat all checks before proceeding.
3. Confirm that every check exited with code 0 and that all workloads use the same agreement. The command checks each configuration independently. It does not connect to the database, start an evaluation or check Neo4j acceptance.

To upgrade the chart to a new version, pass the same values as for the install, including the Infrahub and Neo4j license values that you set at install. If you replace a value that OpsMill or Neo4j gave your organization with `eval`, the upgraded installation runs as an evaluation.

```sh
helm upgrade infrahub path/to/infrahub/chart \
  --set infrahub.licenseAgreement="<the value you accepted at install>" \
  --set-string neo4jLicenseAgreement="<the value you accepted at install>" \
  --set-string infrahub.neo4j.neo4j.acceptLicenseAgreement="<the value you accepted at install>"
```

## Uninstalling the Chart

To uninstall/delete the `infrahub` deployment:

```sh
helm delete infrahub
```

## Persistence

The chart offers the ability to configure persistence for the database and other components. Check the `persistence` section of each component in `values.yaml` for more details.

## OpenShift

The chart pins a uid/gid on most pods (1000 for Infrahub, Prefect and Valkey, 7474 for Neo4j, 1001 for the Bitnami PostgreSQL chart). OpenShift's default `restricted-v2` SCC rejects those: it assigns a uid from the range allocated to the namespace instead. `values.openshift.yaml` clears them all. It also moves what the Infrahub image leaves unwritable for an arbitrary uid onto storage the SCC's fsGroup makes writable: `/prom_shared`, `/opt/infrahub/git`, and the home directory, which holds Prefect's `.prefect` directory and the global git configuration the task worker writes at startup. Without a writable git configuration, the task worker cannot apply `git.tls_ca_file` or `git.tls_insecure`, and cloning from an HTTPS remote behind a private CA fails certificate verification. Layer the overlay after a config preset:

```sh
helm install infrahub-enterprise path/to/infrahub-enterprise/chart \
  -f values.medium.yaml -f values.openshift.yaml \
  --set infrahub.licenseAgreement=eval \
  --set-string neo4jLicenseAgreement=eval \
  --set-string infrahub.neo4j.neo4j.acceptLicenseAgreement=eval
```

Pass it as a values file. `--set <key>=null` is ignored by Helm 3, which keeps the chart default, and overriding a security context with `{}` never works on either Helm version because Helm merges maps. Helm 3 also prints a `cannot overwrite table with non table` warning for each cleared block; it is cosmetic, the block is still dropped.

Use the overlay only on a cluster that assigns a uid of its own. Plain Kubernetes does not: with the security contexts gone, every container falls back to the uid baked into its image, which for the Neo4j and Valkey images is root: Neo4j refuses to start, and Kubernetes does not start the Valkey container, which the Valkey chart marks `runAsNonRoot`.

## Requirements

| Repository | Name | Version |
|------------|------|---------|
| oci://registry.opsmill.io/opsmill/chart | infrahub | 5.0.0 |

## Values

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| infrahub.global.imagePullPolicy | string | `"IfNotPresent"` |  |
| infrahub.global.infrahubRepository | string | `"opsmill/infrahub-enterprise"` |  |
| infrahub.global.kubernetesClusterDomain | string | `"cluster.local"` |  |
| infrahub.infrahubDemoData.command[0] | string | `"sh"` |  |
| infrahub.infrahubDemoData.command[1] | string | `"-c"` |  |
| infrahub.infrahubDemoData.command[2] | string | `"infrahubctl schema load community/models/base --wait 30 && infrahubctl run community/models/infrastructure_edge.py && infrahubctl menu load community/models/base_menu.yml && infrahubctl repository add demo-edge https://github.com/opsmill/infrahub-demo-edge --read-only"` |  |
| infrahub.infrahubServer.infrahubServer.args[0] | string | `"gunicorn"` |  |
| infrahub.infrahubServer.infrahubServer.args[1] | string | `"--config"` |  |
| infrahub.infrahubServer.infrahubServer.args[2] | string | `"/source/community/backend/infrahub/serve/gunicorn_config.py"` |  |
| infrahub.infrahubServer.infrahubServer.args[3] | string | `"-w"` |  |
| infrahub.infrahubServer.infrahubServer.args[4] | string | `"2"` |  |
| infrahub.infrahubServer.infrahubServer.args[5] | string | `"--logger-class"` |  |
| infrahub.infrahubServer.infrahubServer.args[6] | string | `"infrahub.serve.log.GunicornLogger"` |  |
| infrahub.infrahubServer.infrahubServer.args[7] | string | `"infrahub_enterprise.server:app"` |  |
| infrahub.infrahubServer.infrahubServer.env.INFRAHUB_ALLOW_ANONYMOUS_ACCESS | string | `"true"` |  |
| infrahub.infrahubServer.infrahubServer.env.INFRAHUB_CACHE_PORT | int | `6379` |  |
| infrahub.infrahubServer.infrahubServer.env.INFRAHUB_DB_TYPE | string | `"neo4j"` |  |
| infrahub.infrahubServer.infrahubServer.env.INFRAHUB_GIT_REPOSITORIES_DIRECTORY | string | `"/opt/infrahub/git"` |  |
| infrahub.infrahubServer.infrahubServer.env.INFRAHUB_INITIAL_ADMIN_TOKEN | string | `"06438eb2-8019-4776-878c-0941b1f1d1ec"` |  |
| infrahub.infrahubServer.infrahubServer.env.INFRAHUB_INITIAL_AGENT_TOKEN | string | `"44af444d-3b26-410d-9546-b758657e026c"` |  |
| infrahub.infrahubServer.infrahubServer.env.INFRAHUB_LOG_LEVEL | string | `"INFO"` |  |
| infrahub.infrahubServer.infrahubServer.env.INFRAHUB_PRODUCTION | string | `"false"` |  |
| infrahub.infrahubServer.infrahubServer.env.INFRAHUB_SECURITY_SECRET_KEY | string | `"327f747f-efac-42be-9e73-999f08f86b92"` |  |
| infrahub.infrahubServer.infrahubServer.env.INFRAHUB_WORKFLOW_ADDRESS | string | `"prefect-server"` |  |
| infrahub.infrahubServer.infrahubServer.env.INFRAHUB_WORKFLOW_DEFAULT_WORKER_TYPE | string | `"infrahubentasync"` |  |
| infrahub.infrahubServer.infrahubServer.env.INFRAHUB_WORKFLOW_PORT | int | `4200` |  |
| infrahub.infrahubServer.infrahubServer.env.PREFECT_API_URL | string | `"http://prefect-server:4200/api"` |  |
| infrahub.infrahubServer.infrahubServer.securityContext.allowPrivilegeEscalation | bool | `false` |  |
| infrahub.infrahubServer.podSecurityContext.fsGroup | int | `1000` |  |
| infrahub.infrahubServer.podSecurityContext.runAsGroup | int | `1000` |  |
| infrahub.infrahubServer.podSecurityContext.runAsNonRoot | bool | `true` |  |
| infrahub.infrahubServer.podSecurityContext.runAsUser | int | `1000` |  |
| infrahub.infrahubTaskWorker.infrahubTaskWorker.args[0] | string | `"prefect"` |  |
| infrahub.infrahubTaskWorker.infrahubTaskWorker.args[1] | string | `"worker"` |  |
| infrahub.infrahubTaskWorker.infrahubTaskWorker.args[2] | string | `"start"` |  |
| infrahub.infrahubTaskWorker.infrahubTaskWorker.args[3] | string | `"--type"` |  |
| infrahub.infrahubTaskWorker.infrahubTaskWorker.args[4] | string | `"infrahubentasync"` |  |
| infrahub.infrahubTaskWorker.infrahubTaskWorker.args[5] | string | `"--pool"` |  |
| infrahub.infrahubTaskWorker.infrahubTaskWorker.args[6] | string | `"infrahub-worker"` |  |
| infrahub.infrahubTaskWorker.infrahubTaskWorker.args[7] | string | `"--with-healthcheck"` |  |
| infrahub.infrahubTaskWorker.infrahubTaskWorker.securityContext.allowPrivilegeEscalation | bool | `false` |  |
| infrahub.infrahubTaskWorker.podSecurityContext.fsGroup | int | `1000` |  |
| infrahub.infrahubTaskWorker.podSecurityContext.runAsGroup | int | `1000` |  |
| infrahub.infrahubTaskWorker.podSecurityContext.runAsNonRoot | bool | `true` |  |
| infrahub.infrahubTaskWorker.podSecurityContext.runAsUser | int | `1000` |  |
| infrahub.licenseAgreement | string | `""` | Acceptance of the Infrahub license agreement at https://opsmill.com/legal: set it to `"eval"` to evaluate Infrahub Enterprise. An organization with a contract with OpsMill sets the value that OpsMill gave it. Quote the value. Helm refuses to install, upgrade or render the chart while the value is empty. Infrahub checks the value itself: the API servers and task workers do not start with a value that Infrahub does not accept. Set it here even when you pass environment variables through `envFromExistingSecrets`: the chart cannot read a Secret, and the value set here takes precedence over a Secret on the API server, the task workers and the upgrade job. |
| infrahub.neo4j.neo4j.acceptLicenseAgreement | string | `""` | Accepts the Neo4j Enterprise license terms at https://neo4j.com/terms/licensing/. Set to "eval" to evaluate Neo4j Enterprise, or to "yes" if your organization has a Neo4j Enterprise license. When `infrahub.neo4j.enabled` is true, the Neo4j chart refuses to install, upgrade or render until you set it. Its error message names this value `neo4j.acceptLicenseAgreement`. |
| infrahub.neo4j.neo4j.edition | string | `"enterprise"` |  |
| infrahub.prefect-server.backgroundServices.command[0] | string | `"/usr/bin/tini"` |  |
| infrahub.prefect-server.backgroundServices.command[1] | string | `"-g"` |  |
| infrahub.prefect-server.backgroundServices.command[2] | string | `"--"` |  |
| infrahub.prefect-server.backgroundServices.podLabels.infrahub/service | string | `"task-manager-background-svc"` |  |
| infrahub.prefect-server.backgroundServices.runAsSeparateDeployment | bool | `false` |  |
| infrahub.prefect-server.global.prefect.image.repository | string | `"registry.opsmill.io/opsmill/infrahub-enterprise"` |  |
| infrahub.prefect-server.migrations.enabled | bool | `false` |  |
| infrahub.prefect-server.server.args[0] | string | `"sh"` |  |
| infrahub.prefect-server.server.args[1] | string | `"-c"` |  |
| infrahub.prefect-server.server.args[2] | string | `"if [ -n \"$PREFECT_REDIS_MESSAGING_URL\" ]; then export INFRAHUB_CACHE_URL=\"${INFRAHUB_CACHE_URL:-$PREFECT_REDIS_MESSAGING_URL}\"; else export INFRAHUB_CACHE_ADDRESS=\"$PREFECT_REDIS_MESSAGING_HOST\"; fi; exec gunicorn -k uvicorn.workers.UvicornWorker -b 0.0.0.0:4200 'infrahub.prefect_server.app:create_infrahub_prefect()'"` |  |
| infrahub.prefect-server.server.command[0] | string | `"/usr/bin/tini"` |  |
| infrahub.prefect-server.server.command[1] | string | `"-g"` |  |
| infrahub.prefect-server.server.command[2] | string | `"--"` |  |
| infrahub.prefect-server.server.containerSecurityContext.readOnlyRootFilesystem | bool | `false` |  |
| infrahub.prefect-server.server.containerSecurityContext.runAsUser | int | `1000` |  |
| infrahub.prefect-server.server.env[0].name | string | `"PREFECT_UI_SERVE_BASE"` |  |
| infrahub.prefect-server.server.env[0].value | string | `"/"` |  |
| infrahub.prefect-server.server.podSecurityContext.fsGroup | int | `1000` |  |
| infrahub.prefect-server.server.podSecurityContext.runAsUser | int | `1000` |  |
| neo4jLicenseAgreement | string | `""` | Confirm the Neo4j terms at https://neo4j.com/terms/licensing/ for the bundled database. Set this and `infrahub.neo4j.neo4j.acceptLicenseAgreement` to the same quoted string. Use `"eval"` for evaluation or `"yes"` for a licensed deployment. Omit both with external Neo4j. |

----------------------------------------------
Autogenerated from chart metadata using [helm-docs v1.14.2](https://github.com/norwoodj/helm-docs/releases/v1.14.2)

For more detailed configuration and additional parameters, refer to the `values.yaml` file.

