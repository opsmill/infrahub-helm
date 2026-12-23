# infrahub

A Helm chart to deploy Infrahub on Kubernetes

**Homepage:** <https://github.com/opsmill/infrahub-helm>

## Infrahub Configuration

The Infrahub configuration is structured as follows:

- The `internal_address` is dynamically set based on the release name, namespace, and cluster domain.
- Database, broker, cache, and other service addresses are set dynamically, referring to the relevant services within the Kubernetes cluster.
- Ports for services like the database and cache are pulled from the `values.yaml` file, ensuring flexibility and ease of configuration changes.

Using environment variables is also possible and recommended to set or override existing configuration values.

It is possible to use Kubernetes secrets to configure credentials required by Infrahub such as the database credentials.
The `envFromExistingSecret` parameter is available to pass environment variables from Kubernetes secrets.

## Valkey server for the cache and the message bus

The chart installs Valkey for the cache and the message bus of Infrahub (`valkey.enabled`), from the [official Valkey chart](https://github.com/valkey-io/valkey-helm/tree/valkey-1.1.1/valkey). The values under the `valkey` key are those of the Valkey chart. Charts earlier than 5.0.0 installed Redis from the Bitnami chart under the `redis` key: the chart refuses to install while your values still have a `redis` key. By default, Valkey runs in one pod of the Deployment `<release>-cache`, behind the Service of the same name.

## Message bus

Infrahub runs its message bus on the Valkey that the chart installs for the cache (`valkey.enabled`), with the `redis` driver of the message bus. The chart does not install RabbitMQ. It sets these variables on the API server, the task workers, the upgrade job and the demo data job:

- `INFRAHUB_BROKER_DRIVER=redis`, also when `valkey.enabled` is false, because Infrahub uses the `rabbitmq` driver by default.
- `INFRAHUB_BROKER_ADDRESS` and `INFRAHUB_BROKER_PORT`, set to the Service of the bundled Valkey (`<release>-cache` by default) and to `valkey.service.port`, only when `valkey.enabled` is true.

A variable that you set in `global.env`, `infrahubServer.infrahubServer.env`, `infrahubTaskWorker.infrahubTaskWorker.env` or `infrahubDemoData.env` replaces the value that the chart sets. The upgrade job uses the variables of the API server, and `global.env` does not reach the demo data job. A variable in a Secret of `envFromExistingSecrets` does not replace it, because Kubernetes gives `env` precedence over `envFrom`.

The `redis` driver is experimental in Infrahub and needs Redis 7.2 or later. The message bus uses database 0 of Valkey, like the cache, and prefixes its keys with `INFRAHUB_BROKER_NAMESPACE` (`infrahub` by default). The bundled Valkey has no persistent volume (`valkey.persistence.enabled: false`), so the messages that wait in Valkey are lost when the Valkey pod is replaced.

### Your own Redis

When `valkey.enabled` is false, the chart sets no address for the cache or the message bus. Set them in `global.env`, so that every Infrahub pod reads them, for a Redis 7.2 or later:

- `INFRAHUB_BROKER_URL`, a `redis://`, `rediss://`, `redis+sentinel://` or `rediss+sentinel://` URL, which takes precedence over the address and the port. With a Sentinel URL, Infrahub follows a failover. You can pass this variable from a Secret of `envFromExistingSecrets`, because the chart does not set it.
- Or `INFRAHUB_BROKER_ADDRESS` and `INFRAHUB_BROKER_PORT` (6379 by default), with `INFRAHUB_BROKER_TLS_ENABLED`, `INFRAHUB_BROKER_TLS_INSECURE` and `INFRAHUB_BROKER_TLS_CA_FILE` for TLS.
- `INFRAHUB_BROKER_USERNAME` and `INFRAHUB_BROKER_PASSWORD` when the Redis requires them. Infrahub does not send these two settings while they keep their default value, `infrahub`.
- The `INFRAHUB_CACHE_*` variables of the cache, which can point at the same Redis.

Infrahub does not start when `INFRAHUB_BROKER_URL` is set and `INFRAHUB_BROKER_DRIVER` is not `redis`. The `redis` driver does not work on a Redis Cluster. See the `INFRAHUB_BROKER_*` settings in the [Infrahub configuration reference](https://docs.infrahub.app/reference/configuration).

## Prerequisites

- Kubernetes 1.12+
- Helm 3.0+
- PV provisioner support in the underlying infrastructure (if persistence is required)

## Installing the Chart

To install the chart with the release name `infrahub`:

```sh
helm install infrahub path/to/infrahub/chart
```

## Upgrading the Chart

To upgrade the chart to a new version:

```sh
helm upgrade infrahub path/to/infrahub/chart
```

## Uninstalling the Chart

To uninstall/delete the `infrahub` deployment:

```sh
helm delete infrahub
```

## Persistence

The chart offers the ability to configure persistence for the database and other components. Check the `persistence` section of each component in `values.yaml` for more details.

## Task manager

The task manager is the Prefect API server that Infrahub runs its tasks through. The chart installs it from a copy of the `prefect-server` chart of Prefect. Set the values of that chart, which its [README](charts/prefect-server/README.md) lists, under the `prefect-server` key.

- The task manager runs the image that you set for Infrahub under `global`. If you pull the images from your own registry, also set `prefect-server.global.prefect.image.registry`.
- The task manager must read the same cache, retention and size settings as the other Infrahub pods. Set them in `global.env`, for example `INFRAHUB_CACHE_ADDRESS` or `INFRAHUB_SIZE`. The installation stops with a message when a setting that the task manager uses has another value on the API server. Keep passwords, or the complete `INFRAHUB_CACHE_URL`, in a Secret, and name it in `global.envFromExistingSecrets`. A Secret cannot set the address or the port of the cache, because the chart sets them.
- The chart installs a PostgreSQL 18 database for the task manager, under `prefect-server.postgres`. It has no persistent volume by default, so the task history is lost each time the database pod restarts. Set `prefect-server.postgres.persistence.enabled` to `true` to keep it. [Database of the task manager](https://github.com/opsmill/infrahub-helm/blob/stable/docs/task-manager-database.md) describes how to set its passwords, how to use your own PostgreSQL server, and what to do after the content of the database is lost.
- Run one replica of the task manager. To run more, use the [`infrahub-enterprise` chart](https://github.com/opsmill/infrahub-helm/tree/stable/charts/infrahub-enterprise#background-services-of-the-task-manager), which runs the background services of the task manager in their own Deployment.

## Upgrading from a chart version before 6.0.0

From version 6.0.0, the database of the task manager is PostgreSQL 18 instead of PostgreSQL 14, and its values are under `prefect-server.postgres` instead of `prefect-server.postgresql`. The upgrade stops with a message, and changes nothing in the cluster, while your values hold the `prefect-server.postgresql` key.

`helm upgrade` does not copy the content of the database. Before you upgrade, view [Upgrading from a chart version before 6.0.0](https://github.com/opsmill/infrahub-helm/blob/stable/docs/task-manager-database.md#upgrading-from-a-chart-version-before-600), which lists the new keys and the steps that keep the task history.

## Upgrading from a chart version before 5.0.0

Before you upgrade:

1. If your values set `global.infrahubTag`, set it to an Infrahub 1.13 or later version, or remove it to use the version that the chart installs by default.
2. Move the `redis` values to `valkey`, with the keys of the Valkey chart, and remove the `rabbitmq` values.
3. Replace the `PREFECT_*` variables of your `env` values with Infrahub settings, as [Move task manager settings to the Infrahub configuration](https://docs.infrahub.app/release-notes/deprecation-guides/task-manager-settings) describes. Also remove `INFRAHUB_WORKFLOW_ADDRESS` and `INFRAHUB_WORKFLOW_PORT`, unless the task manager runs outside the release: the chart now sets them.
4. If you use your own cache server, move its `INFRAHUB_CACHE_*` variables from the `env` of the API server and the task workers to `global.env`, so that the task manager also reads them.
5. Remove the values under `prefect-server` that repeat the image of Infrahub, start the task manager with `uvicorn --factory`, or name the cache server `<release>-cache-master`.
6. If you run the background services in their own Deployment, set `prefect-server.backgroundServices.command` to `["/usr/bin/tini", "-g", "--"]` and `prefect-server.backgroundServices.args` to `["infrahub", "tasks", "background-services"]`.
7. Replace the host name `prefect-server` with `infrahub-task-manager` wherever you use it, for example in your own Ingress. The upgrade replaces the Deployment and the Service of the task manager with new ones of this name, and the task manager is not available until its new pod is ready. The database changes in version 6.0.0: also follow [Upgrading from a chart version before 6.0.0](#upgrading-from-a-chart-version-before-600).

## Requirements

| Repository | Name | Version |
|------------|------|---------|
|  | prefect-server | 2026.10.21032730 |
| https://helm.neo4j.com/neo4j/ | neo4j | 2026.10.1 |
| https://valkey.io/valkey-helm/ | valkey | 1.1.1 |
| oci://registry.opsmill.io/opsmill/chart | infrahub-backup | 1.8.0 |
| oci://registry.opsmill.io/opsmill/chart | infrahub-mcp | 0.2.0 |
| oci://registry.opsmill.io/opsmill/chart | infrahub-observability | 0.4.0 |

## Values

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| emma.affinity | object | `{}` | Affinity for the emma pods |
| emma.enabled | bool | `false` | Whether to enable Emma |
| emma.env.STREAMLIT_SERVER_BASE_URL_PATH | string | `"/emma"` |  |
| emma.imageName | string | `"opsmill/emma"` |  |
| emma.imageRegistry | string | `"registry.opsmill.io"` |  |
| emma.nodeSelector | object | `{}` | Node selector for the emma pods |
| emma.podSecurityContext | object | `{}` | Pod security context for the emma pods |
| emma.ports[0].name | string | `"interface"` |  |
| emma.ports[0].port | int | `8501` |  |
| emma.ports[0].targetPort | int | `8501` |  |
| emma.priorityClassName | string | `""` | Priority class name for the emma pods |
| emma.resources | object | `{}` | Resources request and limit to apply for emma |
| emma.revisionHistoryLimit | int | `10` | Revision history limit for the emma Deployment |
| emma.securityContext | object | `{}` | Container security context for the emma container |
| emma.tolerations | list | `[]` | Tolerations for the emma pods |
| emma.topologySpreadConstraints | list | `[]` | Topology spread constraints for the emma pods |
| emma.tty | bool | `false` | Whether to allocate a TTY for the emma container |
| emma.type | string | `"ClusterIP"` |  |
| emma.version | string | `"latest"` |  |
| global.commonAnnotations | object | `{}` | Annotations to use for all installed Kubernetes resources |
| global.commonLabels | object | `{}` | Labels to use for all installed Kubernetes resources |
| global.env | object | `{}` | Environment variables for the pods that load the Infrahub configuration: the API server, the task workers, the task manager, its background services and the upgrade job. Set here the settings that all of them need, such as `INFRAHUB_CACHE_ADDRESS`, `INFRAHUB_CACHE_URL` or `INFRAHUB_SIZE`, so that every pod reads the same value. The same variable in the `env` of one component takes precedence over the value set here. |
| global.envFromExistingSecrets | list | `[]` | Names of existing Secrets whose keys become environment variables of the API server, the task workers, the task manager, its background services and the upgrade job. A Secret cannot replace a variable that the chart sets, such as `INFRAHUB_CACHE_ADDRESS` and `INFRAHUB_CACHE_PORT`: set these in `global.env`. When a Secret listed for one component holds the same variable, that Secret takes precedence. For the task manager, that Secret is `prefect-server.server.extraEnvVarsSecret`, and for its background services it is `prefect-server.backgroundServices.extraEnvVarsSecret`. |
| global.imagePullPolicy | string | `"IfNotPresent"` | Default image pull policy |
| global.imagePullSecrets | list | `[]` | Image pull secrets |
| global.infrahubImageFlavor | string | `""` | Flavor of the Infrahub image (e.g. `avd`). When set, it is appended to the image tag as `<tag>-<flavor>`, whether the tag comes from `global.infrahubTag` or defaults to the chart appVersion. This selects a flavored image without pinning the image tag, so upgrading the chart alone is enough to track new versions. |
| global.infrahubRepository | string | `"opsmill/infrahub"` | Repository for Infrahub images |
| global.kubernetesClusterDomain | string | `"cluster.local"` | Kubernetes cluster domain |
| global.podLabels | object | `{}` | Labels to use for all configured pods |
| global.tracing | object | `{"enabled":false,"endpoint":"","insecure":true,"protocol":"grpc"}` | Send traces to an OTLP collector. When enabled, INFRAHUB_TRACE_* env vars are injected into the server and task-worker Deployments. Implied true when the bundled Tempo collector is deployed (i.e. both `infrahub-observability.enabled` and `infrahub-observability.tempo.enabled` are true). Pair with the infrahub-observability chart (Tempo endpoint: <release>-tempo:4317) or any other OTLP-compatible collector. |
| global.tracing.enabled | bool | `false` | Enable tracing instrumentation on server and task-worker pods. Implied true when the bundled Tempo collector is deployed. Disabling `infrahub-observability.tempo` (e.g. to export to an external OTLP collector) leaves this as the sole switch: set it true and provide `endpoint` for your own collector, or keep it false to inject nothing. |
| global.tracing.endpoint | string | `""` | OTLP endpoint. For grpc protocol, use host:port (no scheme). For http/protobuf, use a full URL. Example: "obs-tempo:4317". When empty and the bundled Tempo collector is deployed, defaults to "<release>-tempo:4317". |
| global.tracing.insecure | bool | `true` | Skip TLS verification when talking to the collector. |
| global.tracing.protocol | string | `"grpc"` | OTLP protocol. One of: grpc, http/protobuf. |
| infrahub-backup.backup | object | `{"enabled":false,"mode":"cronjob","schedule":"0 2 * * *","storage":{"s3":{"bucket":"","endpoint":"","prefix":"","region":"us-east-1","secretName":""},"type":"s3"}}` | Backup configuration |
| infrahub-backup.enabled | bool | `false` | Whether to enable Infrahub Backup |
| infrahub-backup.restore | object | `{"enabled":false,"s3":{"bucket":"","endpoint":"","key":"","region":"us-east-1","secretName":""}}` | Restore configuration |
| infrahub-mcp.enabled | bool | `false` | Whether to enable Infrahub MCP Server |
| infrahub-mcp.infrahub | object | `{"address":"","apiToken":{"value":""}}` | Infrahub connection for the MCP server. Set `address` to the in-cluster Infrahub URL (e.g. "http://<release>-infrahub-server:8000") and provide an API token via `apiToken.value` or `apiToken.existingSecret`. |
| infrahub-mcp.mcp | object | `{"authMode":"none","logLevel":"info","readOnly":false}` | MCP server settings |
| infrahub-observability.enabled | bool | `false` | Deploy the infrahub-observability subchart. Implies tracing on only when its bundled Tempo collector (`tempo.enabled`, default true) is kept. |
| infrahubDemoData.affinity | object | `{}` | Affinity for the demo data job pod |
| infrahubDemoData.backoffLimit | int | `4` | Backoff limit for the Kubernetes job that will load the data |
| infrahubDemoData.command | list | `["sh","-c","infrahubctl schema load models/base --wait 30 && infrahubctl run models/infrastructure_edge.py && infrahubctl menu load models/base_menu.yml && infrahubctl repository add demo-edge https://github.com/opsmill/infrahub-demo-edge --read-only"]` | Container entrypoint for the demo data loading job |
| infrahubDemoData.enabled | bool | `false` | Whether to enable loading of demo data |
| infrahubDemoData.env.INFRAHUB_API_TOKEN | string | `"06438eb2-8019-4776-878c-0941b1f1d1ec"` | Infrahub API token that will be used when loading the data |
| infrahubDemoData.imageRegistry | string | `"registry.opsmill.io"` | Image registry to use for the Kubernetes job |
| infrahubDemoData.nodeSelector | object | `{}` | Node selector for the demo data job pod |
| infrahubDemoData.podSecurityContext | object | `{}` | Pod security context for the demo data job pod |
| infrahubDemoData.priorityClassName | string | `""` | Priority class name for the demo data job pod |
| infrahubDemoData.resources | object | `{}` | Resources request and limit to apply for the demo data job |
| infrahubDemoData.securityContext | object | `{}` | Container security context for the demo data job container |
| infrahubDemoData.tolerations | list | `[]` | Tolerations for the demo data job pod |
| infrahubServer.affinity | object | `{}` | Affinity for the server pods |
| infrahubServer.gatewayApi | object | `{"enabled":false,"gateway":{"annotations":{},"className":"","enabled":false,"labels":{},"listeners":[],"name":""},"httpRoute":{"annotations":{},"extraRules":[],"hostnames":[],"labels":{},"name":"","parentRefs":[],"path":"/"}}` | Gateway API configuration for the Infrahub API server ref: https://gateway-api.sigs.k8s.io/ Mutually exclusive with infrahubServer.ingress |
| infrahubServer.gatewayApi.enabled | bool | `false` | Whether to enable Gateway API HTTPRoute for the Infrahub API server |
| infrahubServer.gatewayApi.gateway.annotations | object | `{}` | Additional annotations for the Gateway resource |
| infrahubServer.gatewayApi.gateway.className | string | `""` | GatewayClass name (required when gateway.enabled is true) |
| infrahubServer.gatewayApi.gateway.enabled | bool | `false` | Whether to create a Gateway resource (most users will reference an existing Gateway via httpRoute.parentRefs) |
| infrahubServer.gatewayApi.gateway.labels | object | `{}` | Additional labels for the Gateway resource |
| infrahubServer.gatewayApi.gateway.listeners | list | `[]` | Gateway listeners configuration |
| infrahubServer.gatewayApi.gateway.name | string | `""` | Gateway resource name (defaults to "<fullname>-gateway") |
| infrahubServer.gatewayApi.httpRoute.annotations | object | `{}` | Additional annotations for the HTTPRoute resource |
| infrahubServer.gatewayApi.httpRoute.extraRules | list | `[]` | Additional HTTPRoute rules beyond the auto-generated ones |
| infrahubServer.gatewayApi.httpRoute.hostnames | list | `[]` | Hostnames that this HTTPRoute should match |
| infrahubServer.gatewayApi.httpRoute.labels | object | `{}` | Additional labels for the HTTPRoute resource |
| infrahubServer.gatewayApi.httpRoute.name | string | `""` | HTTPRoute resource name (defaults to "<fullname>-httproute") |
| infrahubServer.gatewayApi.httpRoute.parentRefs | list | `[]` | Parent Gateway references |
| infrahubServer.gatewayApi.httpRoute.path | string | `"/"` | Path prefix for the default matching rule |
| infrahubServer.infrahubServer.args | list | `["gunicorn","--config","/source/backend/infrahub/serve/gunicorn_config.py","-w","2","--logger-class","infrahub.serve.log.GunicornLogger","infrahub.server:app"]` | Container arguments for the API server |
| infrahubServer.infrahubServer.env | object | `{"INFRAHUB_ALLOW_ANONYMOUS_ACCESS":"true","INFRAHUB_DB_TYPE":"neo4j","INFRAHUB_GIT_REPOSITORIES_DIRECTORY":"/opt/infrahub/git","INFRAHUB_INITIAL_ADMIN_TOKEN":"06438eb2-8019-4776-878c-0941b1f1d1ec","INFRAHUB_INITIAL_AGENT_TOKEN":"44af444d-3b26-410d-9546-b758657e026c","INFRAHUB_LOG_LEVEL":"INFO","INFRAHUB_PRODUCTION":"false","INFRAHUB_SECURITY_SECRET_KEY":"327f747f-efac-42be-9e73-999f08f86b92"}` | Container environment for the API server |
| infrahubServer.infrahubServer.envFromExistingSecret | DEPRECATED | `""` | Name of an existing secret to use for environment variables. Use envFromExistingSecrets instead. @deprecated Use envFromExistingSecrets instead |
| infrahubServer.infrahubServer.envFromExistingSecrets | list | `[]` | List of existing secrets to use for environment variables |
| infrahubServer.infrahubServer.extraVolumeMounts | list | `[]` | Extra volumeMounts for the server pod, also added to the upgrade job |
| infrahubServer.infrahubServer.extraVolumes | list | `[]` | Extra volumes for the server pod, also added to the upgrade job |
| infrahubServer.infrahubServer.imagePullPolicy | string | `"Always"` | Image pull policy for the API server |
| infrahubServer.infrahubServer.imageRegistry | string | `"registry.opsmill.io"` | Image registry to use for the API server |
| infrahubServer.infrahubServer.livenessProbe | object | `{"failureThreshold":20,"httpGet":{"path":"/api/config","port":8000,"scheme":"HTTP"},"initialDelaySeconds":10,"periodSeconds":5,"timeoutSeconds":5}` | Liveness probe to use for the API server |
| infrahubServer.infrahubServer.readinessProbe | object | `{"failureThreshold":20,"httpGet":{"path":"/api/config","port":8000,"scheme":"HTTP"},"initialDelaySeconds":10,"periodSeconds":5,"timeoutSeconds":5}` | Readiness probe to use for the API server |
| infrahubServer.infrahubServer.startupProbe | object | `{"failureThreshold":60,"httpGet":{"path":"/api/config","port":8000,"scheme":"HTTP"},"periodSeconds":5,"timeoutSeconds":5}` | Startup probe to use for the API server. Gates the liveness and readiness probes so a slow start is not mistaken for a hung process. Startup can take several minutes when dozens of active branches with different schemas are present, which slows down the start process. failureThreshold * periodSeconds = 300s (5 min) startup budget. |
| infrahubServer.infrahubServer.tty | bool | `false` | Whether to allocate a TTY for the API server container |
| infrahubServer.ingress.annotations | string | `nil` | Annotations to configure on the ingress |
| infrahubServer.ingress.enabled | bool | `true` | Whether to enable Ingress for the Infrahub API server |
| infrahubServer.ingress.hostname | string | `"infrahub-cluster.local"` | Hostname to configure for the ingress |
| infrahubServer.nodeSelector | object | `{}` | Node selector for the server pods |
| infrahubServer.persistence.accessMode | string | `"ReadWriteOnce"` |  |
| infrahubServer.persistence.enabled | bool | `true` | Whether to enable data persistence for the Infrahub API server |
| infrahubServer.persistence.size | string | `"1Gi"` |  |
| infrahubServer.podLabels | object | `{"infrahub/service":"server"}` | Pod labels for the server pods |
| infrahubServer.podSecurityContext | object | `{}` | Pod security context for the server pods |
| infrahubServer.ports | list | `[]` | @deprecated Use `infrahubServer.service.ports` instead. This field will be removed in a future release. |
| infrahubServer.priorityClassName | string | `""` | Priority class name for the server pods |
| infrahubServer.replicas | int | `1` | Number of replicas of the Infrahub API server |
| infrahubServer.resources | object | `{}` | Resources request and limit to apply for the Infrahub API server |
| infrahubServer.revisionHistoryLimit | int | `10` | Revision history limit for the server Deployment |
| infrahubServer.service.ports[0].name | string | `"interface"` |  |
| infrahubServer.service.ports[0].port | int | `8000` | Port on which to expose the API server service |
| infrahubServer.service.ports[0].targetPort | int | `8000` | Port on which Infrahub API server listens |
| infrahubServer.service.type | string | `"ClusterIP"` | Service type for the Infrahub API server |
| infrahubServer.tolerations | list | `[]` | Tolerations for the server pods |
| infrahubServer.topologySpreadConstraints | list | `[]` | Topology spread constraints for the server pods |
| infrahubServer.type | string | `""` | @deprecated Use `infrahubServer.service.type` instead. This field will be removed in a future release. |
| infrahubTaskWorker.affinity | object | `{}` | Affinity for the task worker pods |
| infrahubTaskWorker.infrahubTaskWorker.args | list | `["prefect","worker","start","--type","infrahubasync","--pool","infrahub-worker","--with-healthcheck"]` | Container arguments for the task worker |
| infrahubTaskWorker.infrahubTaskWorker.env | object | `{"INFRAHUB_API_TOKEN":"06438eb2-8019-4776-878c-0941b1f1d1ec","INFRAHUB_DB_TYPE":"neo4j","INFRAHUB_GIT_REPOSITORIES_DIRECTORY":"/opt/infrahub/git","INFRAHUB_INITIAL_AGENT_TOKEN":"44af444d-3b26-410d-9546-b758657e026c","INFRAHUB_LOG_LEVEL":"DEBUG","INFRAHUB_PRODUCTION":"false","INFRAHUB_TIMEOUT":"60"}` | Container environment for the task worker |
| infrahubTaskWorker.infrahubTaskWorker.envFromExistingSecret | DEPRECATED | `""` | Name of an existing secret to use for environment variables. Use envFromExistingSecrets instead. @deprecated Use envFromExistingSecrets instead |
| infrahubTaskWorker.infrahubTaskWorker.envFromExistingSecrets | list | `[]` | List of existing secrets to use for environment variables |
| infrahubTaskWorker.infrahubTaskWorker.extraVolumeMounts | list | `[]` | Extra volumeMounts for the task worker pod |
| infrahubTaskWorker.infrahubTaskWorker.extraVolumes | list | `[]` | Extra volumes for the task worker pod |
| infrahubTaskWorker.infrahubTaskWorker.imagePullPolicy | string | `"Always"` | Image pull policy for the task worker |
| infrahubTaskWorker.infrahubTaskWorker.imageRegistry | string | `"registry.opsmill.io"` | Image registry to use for the task worker |
| infrahubTaskWorker.infrahubTaskWorker.readinessProbe | object | `{"failureThreshold":3,"httpGet":{"path":"/health","port":8080},"initialDelaySeconds":10,"periodSeconds":5,"timeoutSeconds":5}` | Readiness probe of the task worker. When `args` contain `--with-healthcheck`, the task worker serves `/health` on port 8080 and answers it with 200 only once its startup has finished, unless it is still waiting for the Prefect server at start. A new task worker that stops at startup then never becomes ready, and a rolling update keeps the running task workers. A started task worker answers 503 when it has not polled the Prefect server for 30 polling intervals. The chart adds the probe only when `args` contain `--with-healthcheck`. If you set `PREFECT_WORKER_WEBSERVER_PORT`, set `httpGet.port` to the same value. Helm merges the probe in your values with this one, so to use another check than `httpGet`, also set `httpGet` to `null`. To remove the probe, set it to `null` in a values file. |
| infrahubTaskWorker.infrahubTaskWorker.tty | bool | `false` | Whether to allocate a TTY for the task worker container |
| infrahubTaskWorker.nodeSelector | object | `{}` | Node selector for the task worker pods |
| infrahubTaskWorker.podLabels | object | `{"infrahub/service":"task-worker"}` | Pod labels for the task worker pods |
| infrahubTaskWorker.podSecurityContext | object | `{}` | Pod security context for the task worker pods |
| infrahubTaskWorker.priorityClassName | string | `""` | Priority class name for the task worker pods |
| infrahubTaskWorker.replicas | int | `2` | Number of replicas of the Infrahub Task Worker |
| infrahubTaskWorker.resources | object | `{}` | Resources request and limit to apply for the task worker |
| infrahubTaskWorker.revisionHistoryLimit | int | `10` | Revision history limit for the task worker Deployment |
| infrahubTaskWorker.strategy | object | `{"rollingUpdate":{"maxUnavailable":0},"type":"RollingUpdate"}` | Update strategy of the task worker Deployment. With `maxUnavailable: 0`, Kubernetes removes a running task worker only after a new one is ready, whatever the number of replicas. Helm merges the strategy in your values with this one, so to use `Recreate`, also set `rollingUpdate` to `null`. |
| infrahubTaskWorker.tolerations | list | `[]` | Tolerations for the task worker pods |
| infrahubTaskWorker.topologySpreadConstraints | list | `[]` | Topology spread constraints for the task worker pods |
| licenseAgreement | string | `""` | Leave empty for Community. For Enterprise, review https://opsmill.com/legal and use `"eval"` or the quoted value OpsMill provided. Sets `INFRAHUB_LICENSE_AGREEMENT` on the API server, task workers and optional upgrade job. |
| neo4j.config."dbms.security.auth_minimum_password_length" | string | `"4"` |  |
| neo4j.config."dbms.security.procedures.unrestricted" | string | `"apoc.*"` |  |
| neo4j.enabled | bool | `true` |  |
| neo4j.jvm | object | `{"additionalJvmArguments":["-XX:-UseBASE64Intrinsics"]}` | Java options added to the Neo4j JVM. The default turns off the accelerated Base64 routine of Java, which mitigates CVE-2026-114938 on x86-64 servers whose processor has AVX-512 VBMI. A list in your own values replaces this list, so keep the option in it. |
| neo4j.logInitialPassword | bool | `false` |  |
| neo4j.nameOverride | string | `"database"` |  |
| neo4j.neo4j.acceptLicenseAgreement | string | `"no"` |  |
| neo4j.neo4j.edition | string | `"community"` |  |
| neo4j.neo4j.labels.infrahub/service | string | `"database"` |  |
| neo4j.neo4j.minimumClusterSize | int | `1` |  |
| neo4j.neo4j.name | string | `"infrahub"` |  |
| neo4j.neo4j.password | string | `"admin"` |  |
| neo4j.neo4j.resources.requests.cpu | string | `"2"` |  |
| neo4j.neo4j.resources.requests.memory | string | `"4Gi"` |  |
| neo4j.services.admin.enabled | bool | `false` |  |
| neo4j.services.neo4j.enabled | bool | `false` |  |
| neo4j.services.neo4j.ports.bolt.enabled | bool | `true` |  |
| neo4j.services.neo4j.ports.bolt.port | int | `7687` |  |
| neo4j.services.neo4j.ports.bolt.targetPort | int | `7687` |  |
| neo4j.volumes.data.mode | string | `"volume"` |  |
| neo4j.volumes.data.volume.emptyDir | object | `{}` |  |
| prefect-server.enabled | bool | `true` | Deploy the task manager. Set it to `false` when the task manager runs outside this release, and set `INFRAHUB_WORKFLOW_ADDRESS` and `INFRAHUB_WORKFLOW_PORT` in `global.env`. |
| prefect-server.fullnameOverride | string | `"infrahub-task-manager"` | Name of the Deployment and the Service of the task manager. For a Service whose name starts with `prefect`, Kubernetes adds environment variables that start with `PREFECT_`, the prefix of the Prefect settings, to the pods. |
| prefect-server.migrations.enabled | bool | `false` | Create the upstream Job that updates the tables of the task manager database. The task manager API server of Infrahub updates them when it starts, so the Job is not needed. |
| prefect-server.postgres.enabled | bool | `true` | Deploy the PostgreSQL database of the task manager. Set it to `false` when the task manager uses another PostgreSQL server, and describe that server in `prefect-server.secret`. |
| prefect-server.postgres.image.imagePullPolicy | string | `"IfNotPresent"` | Image pull policy for PostgreSQL |
| prefect-server.postgres.initdb.scripts."10-task-manager-user-rights.sh" | string | `"#!/bin/sh\nset -e\nif [ -n \"$CUSTOM_USER\" ]; then\npsql -v ON_ERROR_STOP=1 --username \"$POSTGRES_USER\" --dbname \"$POSTGRES_DB\" -v username=\"$CUSTOM_USER\" <<'EOSQL'\nSELECT format('ALTER ROLE %I CREATEDB', :'username') \\gexec\nEOSQL\nfi\n"` | Script that PostgreSQL runs after it has created the user of `prefect-server.postgres.customUser`, when it starts on an empty data directory. It gives this user the right to create databases, which infrahub-backup needs when it restores the database as this user. infrahub-backup does so when the PostgreSQL container runs with a user ID that has no name, as on OpenShift. |
| prefect-server.postgres.nameOverride | string | `"task-manager-db"` | Name of the database resources, after the release name: `<release>-task-manager-db` |
| prefect-server.postgres.persistence.enabled | bool | `false` | Store the database on a persistent volume. When `false`, the task history is lost each time the database pod is deleted. |
| prefect-server.postgres.podLabels.infrahub/service | string | `"task-manager-db"` | infrahub-backup finds the database of the task manager through this label |
| prefect-server.postgres.resources | object | `{"requests":{"cpu":"250m","memory":"256Mi"}}` | Resources request and limit to apply for PostgreSQL |
| prefect-server.server.args | list | `["gunicorn","-k","uvicorn.workers.UvicornWorker","--timeout","300","-b","0.0.0.0:4200","infrahub.prefect_server.app:create_infrahub_prefect()"]` | Arguments of the task manager API server. gunicorn starts one worker process, or the number given in the `WEB_CONCURRENCY` environment variable. The worker updates the tables of the database before it answers gunicorn, so `--timeout` gives it 300 seconds instead of the 30 seconds that gunicorn allows by default. |
| prefect-server.server.command | list | `["/usr/bin/tini","-g","--"]` | Entrypoint of the task manager API server |
| prefect-server.server.podAnnotations | object | `{"checksum/database-connection":"{{ include (print .Template.BasePath \"/secret.yaml\") . | sha256sum }}"}` | Annotations of the task manager pods. The checksum restarts the pods when the connection to the database changes. |
| prefect-server.server.podLabels | object | `{"infrahub/service":"task-manager"}` | Labels of the task manager pods. infrahub-backup finds the task manager through the `infrahub/service` label. |
| prefect-server.serviceAccount.create | bool | `false` | Create a ServiceAccount for the task manager pods |
| serviceAccount | object | `{"annotations":{},"create":false,"name":""}` | ServiceAccount configuration for the Infrahub pods |
| serviceAccount.annotations | object | `{}` | Annotations to add to the ServiceAccount |
| serviceAccount.create | bool | `false` | Create a ServiceAccount for the Infrahub pods |
| serviceAccount.name | string | `""` | Name of the ServiceAccount to use (auto-generated if empty and create is true; if empty and create is false, the field is omitted from pod specs) |
| upgrade.enabled | bool | `false` | Whether to run `infrahub upgrade` as a post-install/pre-upgrade hook job. With an Infrahub 1.13 or later image, the job passes `--no-task-history-cleanup`, because Helm waits at most 5 minutes for a hook by default and the cleanup of a large task history can take longer. To clean up the task history after the upgrade, run `infrahub tasks flush flow-runs` with its `--rewrite` option. |
| upgrade.extraArgs | list | `[]` | Additional arguments passed to the `infrahub upgrade` command, after the arguments the chart sets, e.g. ["--rebase-branches"] to rebase open branches after migrations that require it |
| valkey.enabled | bool | `true` | Deploy Valkey for the cache and the message bus of Infrahub. When false, Infrahub needs your own Redis 7.2 or later: see "Message bus" in the README. |
| valkey.nameOverride | string | `"cache"` |  |
| valkey.persistence | object | `{"enabled":false}` | Store the Valkey data on a persistent volume, of the size `valkey.persistence.size`. Without it, the cache and the messages that wait in it are lost when the pod is replaced. |
| valkey.podLabels | object | `{"infrahub/service":"cache"}` | Labels of the Valkey pod. infrahub-backup finds the cache pod by the label `infrahub/service: cache`. |
| valkey.resources | object | `{"limits":{"cpu":"750m","ephemeral-storage":"2Gi","memory":"1536Mi"},"requests":{"cpu":"500m","ephemeral-storage":"50Mi","memory":"1024Mi"}}` | Resources of the Valkey container |
| valkey.service | object | `{"port":6379}` | Port of the Valkey Service. The chart sets `INFRAHUB_BROKER_PORT` and `INFRAHUB_CACHE_PORT` to it. With separate background services for the task manager, another port also has to be in `global.env.INFRAHUB_CACHE_PORT`. |

----------------------------------------------
Autogenerated from chart metadata using [helm-docs v1.14.2](https://github.com/norwoodj/helm-docs/releases/v1.14.2)

For more detailed configuration and additional parameters, refer to the `values.yaml` file.

