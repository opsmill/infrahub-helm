# infrahub-sync

A Helm chart to deploy Infrahub Sync on Kubernetes

**Homepage:** <https://github.com/opsmill/infrahub-helm>

## What the chart deploys

The chart deploys the same services as the Infrahub Sync `docker-compose.yml`:

- the Sync API, which receives the requests of the `infrahub-sync` command-line client
- one worker, which executes the runs. Set `worker.replicaCount` to run several
- the Prefect server, which hands the runs to the workers. The
  [`prefect-server` chart of Prefect](https://github.com/PrefectHQ/prefect-helm/tree/main/charts/prefect-server)
  installs it
- a bootstrap Job, which creates the PostgreSQL roles and databases, the database schema, the
  object store bucket, the Prefect work pool and the Prefect deployment, then records the Sync
  version and the work pool it set up.
  The Sync API and the worker exit at start until that record matches their version and work
  pool, and Kubernetes restarts them, so they restart a few times before the Job completes
- a PostgreSQL server, which holds the Sync database and the Prefect database. The
  [CloudPirates `postgres` chart](https://github.com/CloudPirates-io/helm-charts/tree/main/charts/postgres)
  installs it from the official `postgres` image
- a Silo object store, which holds the artifacts of the runs

The Sync API, the worker, the Prefect server and the bootstrap Job all run the Sync image.
Infrahub Sync needs a PostgreSQL server and an S3-compatible object store. To use your own instead
of the bundled ones:

- set `postgresql.enabled: false` and
  [use your own PostgreSQL server](#use-your-own-postgresql-server)
- set `objectStore.enabled: false` and `s3.endpointUrl` to
  [use your own object store](#use-your-own-object-store)

The Prefect server is part of Infrahub Sync, and each release runs its own. You cannot run Infrahub
Sync on the Prefect server of Infrahub: the two would share one Prefect configuration, and a
Prefect upgrade of one would depend on the other
([infrahub-sync ADR 0019](https://github.com/opsmill/infrahub-sync/blob/3.0.0a8/dev/adr/0019-prefect-is-an-internal-component-of-sync.md)).

With the bundled PostgreSQL, the Prefect server exits at start until the bootstrap Job has created its
role and its database, and Kubernetes restarts it.

For the full procedure, read the
[Kubernetes deployment](https://docs.infrahub.app/sync/kubernetes-deployment) page of the
Infrahub Sync documentation. Until Infrahub Sync 3.0.0 is released, that page is in the
[documentation preview](https://feature-v3-develop.infrahub-sync.pages.dev/kubernetes-deployment)
built from the `feature/v3-develop` branch.

## The chart is not published yet

The chart is not in the registry yet. Until it is, install it from a checkout of this repository:
replace `oci://registry.opsmill.io/opsmill/chart/infrahub-sync` with `charts/infrahub-sync` in
the commands below. The chart's `appVersion`, 3.0.0a8, is the first Sync pre-release that holds
everything the chart needs: the Prefect server, the start check, `/usr/bin/tini`, local accounts,
stored credentials and adapters installed from Git. The chart starts every Sync container with
`/usr/bin/tini -g --`, so a container from an earlier image, such as 3.0.0a5, fails to start.

## Access to the Sync image

Before Infrahub Sync 3.0.0, the registry serves the Sync image only to invited testers. Create an
image pull Secret with the registry login you received. Name it in `imagePullSecrets`, and in
`prefect-server.global.prefect.image.pullSecrets` for the Prefect server:

```bash
kubectl create namespace infrahub-sync
kubectl -n infrahub-sync create secret docker-registry opsmill-registry \
  --docker-server=registry.opsmill.io \
  --docker-username=<username> \
  --docker-password=<password>
```

## The credentials Secret

The chart refuses to render without credentials. Create a Secret that holds them, and name it in
`global.infrahubSync.existingSecret`. Each key is the variable name of the Compose `.env` file, so
`kubectl create secret generic <name> --from-env-file=.env` creates the Secret from that file. The
PostgreSQL server and the Prefect server read their credentials from the same Secret.

| Key | Required | Read by |
| --- | --- | --- |
| `INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD` | always | Sync API |
| `INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN` | never | Sync API |
| `INFRAHUB_SYNC_ENCRYPTION_KEY` | always | Sync API |
| `INFRAHUB_SYNC_WORKER_TOKEN` | always | Sync API, worker |
| `INFRAHUB_SYNC_PREFECT_AUTH_STRING` | always | Prefect server, Sync API, worker, bootstrap |
| `INFRAHUB_SYNC_S3_ACCESS_KEY` | always | Sync API, worker, bootstrap, bundled object store |
| `INFRAHUB_SYNC_S3_SECRET_KEY` | always | Sync API, worker, bootstrap, bundled object store |
| `INFRAHUB_SYNC_POSTGRES_ADMIN_PASSWORD` | bundled PostgreSQL | PostgreSQL, bootstrap |
| `INFRAHUB_SYNC_PRODUCT_PASSWORD` | bundled PostgreSQL | Sync API, worker, bootstrap |
| `INFRAHUB_SYNC_PREFECT_PASSWORD` | bundled PostgreSQL | Prefect server, bootstrap |
| `INFRAHUB_SYNC_DATABASE_URL` | external PostgreSQL | Sync API, worker, bootstrap |
| `INFRAHUB_SYNC_PREFECT_DATABASE_URL` | external PostgreSQL | Prefect server |

`INFRAHUB_SYNC_PRODUCT_PASSWORD` is used in a connection string, so it must be URL-safe.

To read the PostgreSQL administrator password from another Secret, name that Secret in
`postgresql.auth.existingSecret` and its key in `postgresql.auth.secretKeys.adminPasswordKey`.

`INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD` is the password of the `admin` account of the Sync API: at
least 12 characters. `INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN` is an API token of that account: at
least 16 characters, not starting with `ifs_pat_` or `ifs_ses_`. Without it, the `admin` account
has no token. The Sync API applies both at each start: to change the `admin` password or token,
change the Secret and restart the Sync API, for example with
`kubectl -n infrahub-sync rollout restart deployment/infrahub-sync-api`. The chart cannot read an
existing Secret at render time, so with `global.infrahubSync.existingSecret` the Sync API checks these
rules at start and does not start when a value breaks them. To use the CLI, set
`INFRAHUB_SYNC_API_TOKEN` to the `admin` token or to a token that an account created.

## Stored credentials

The Secret holds no token or password of a source or destination. An administrator stores them
in the Sync API with `infrahub-sync credentials set <name>`, and a package names them. The Sync
API encrypts each value with `INFRAHUB_SYNC_ENCRYPTION_KEY` before it writes it to PostgreSQL.
For each run, the worker reads the values that the run names from the Sync API, with the token of
the `worker` account.

- `INFRAHUB_SYNC_ENCRYPTION_KEY` is 32 bytes, base64-encoded. Only the Sync API receives it.
  Generate one with
  `python -c "import base64,os;print(base64.b64encode(os.urandom(32)).decode())"`. Changing it is
  not supported, and losing it means entering every stored credential again, so keep a copy
  outside the cluster.
- `INFRAHUB_SYNC_WORKER_TOKEN` is the token of the `worker` account. The Sync API applies it at
  each start, and the worker presents it. It follows the rules of the `admin` token and must
  differ from it.
- `worker.apiUrl` sets `INFRAHUB_SYNC_API_URL`, the address at which the worker reaches the Sync
  API. Empty means the Sync API Service of the release, over plain HTTP inside the cluster: the
  worker token and the credential values then cross the pod network unencrypted. The worker also
  accepts an `https://` address and trusts the certificates of `caCertificates`.

The chart checks the key and the worker token at render time when it creates the Secret. With
`global.infrahubSync.existingSecret`, the Sync API checks them at start and does not start when a value
breaks a rule; its message names the variable.

## Adapters

Infrahub Sync includes the Infrahub adapter only. An Adapter Manager or an administrator installs
every other adapter, such as the NetBox adapter, from a Git repository with
`infrahub-sync adapters install`. The chart sets up the places where those installs run:

- The Sync API and the worker install adapter versions into `/var/lib/infrahub-sync-unpack`, a
  directory that allows compiled code. The chart mounts an `emptyDir` volume on disk there, not a
  memory-backed one. The worker also receives `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`. With an
  `emptyDir` volume, a worker installs the active versions again after each restart. To keep them,
  set `worker.adapters.persistence.enabled`, as described in [Workers](#workers).
- The Sync API and the worker read the locked wheels of an adapter from the public package index,
  `https://pypi.org/simple/`. Set `runtime.indexUrl` and `runtime.extraIndexUrls` for another
  index. For an index that needs a password, create a Secret that holds a `netrc` file and name it
  in `runtime.netrcSecret.name`. Any installed adapter can read that file, so use an account that
  can only read the index.
- `proxy.httpProxy`, `proxy.httpsProxy` and `proxy.noProxy` set the proxy variables of the Sync
  API and the worker. The chart adds the Services of the release, `localhost` and `127.0.0.1` to
  `NO_PROXY`. Add the object store endpoint when `s3.endpointUrl` is set, and the sources and
  destinations that a run reaches directly.

The Sync API and the worker need network access to the Git repository of each adapter source and
to the package indexes. Limit it with a network policy that allows those hosts.

## Workers

`worker.replicaCount` sets the number of workers. They take runs from the same Prefect work pool.
The workers are the pods of a StatefulSet, so with `worker.adapters.persistence.enabled` each
worker has a `ReadWriteOnce` volume claim of its own and finds its installed adapter versions there
after a restart. The claim is named after the pod, for example
`adapter-unpack-infrahub-sync-worker-0`.

When a node stops responding, Kubernetes does not start its workers on another node until the node
is back or removed from the cluster, or until you force the deletion of the worker pods. To keep
taking runs, set `worker.replicaCount` to 2 or more and set a pod anti-affinity rule in
`worker.affinity`, so that the workers run on different nodes.

Kubernetes refuses to change the volume claims of an installed StatefulSet. To change a value of
`worker.adapters.persistence` on an installed release, first wait until no run is in progress,
because this stops the workers. Then delete the StatefulSet and upgrade the release:

```bash
kubectl -n infrahub-sync delete statefulset infrahub-sync-worker
helm upgrade infrahub-sync oci://registry.opsmill.io/opsmill/chart/infrahub-sync \
  --namespace infrahub-sync --reuse-values \
  --set worker.adapters.persistence.enabled=true
```

A claim that already exists keeps its size and storage class. Kubernetes also keeps the claims of the
workers when you uninstall the release or lower `worker.replicaCount`. Delete the claims you no
longer need.

## Use your own object store

Infrahub Sync stores the plans and the artifacts of the runs in an S3-compatible object store. To
use one that you already run:

1. Set `objectStore.enabled: false`.
2. Set `s3.endpointUrl` to its address, and `s3.bucket` and `s3.region`. Set
   `s3.addressingStyle: virtual` when the store expects the bucket name in the host name.
3. Put its access key and secret key in `INFRAHUB_SYNC_S3_ACCESS_KEY` and
   `INFRAHUB_SYNC_S3_SECRET_KEY`. The key must be able to read, write and delete the objects of the
   bucket. The bootstrap Job creates the bucket when it is missing, so the key needs that
   permission only when you have not created the bucket.

The store must support conditional writes: it must answer `412 Precondition Failed` to a
`PutObject` with `If-None-Match: *` when the object exists. Infrahub Sync relies on this so that no
write replaces a stored artifact. The bootstrap Job checks it, and fails with
`object-store-unsupported` when the store accepts the second write.

[Garage](https://garagehq.deuxfleurs.fr/) does not support conditional writes yet, so the bootstrap
Job refuses it. Garage pull request
[#1649](https://git.deuxfleurs.fr/Deuxfleurs/garage/pulls/1649), open in December 2026, adds them.

## Use your own PostgreSQL server

Create two roles, each with a database of its own: one for Infrahub Sync, one for its Prefect server.
Put the two connection strings in the credentials Secret, under `INFRAHUB_SYNC_DATABASE_URL`
(`postgresql://...`) and `INFRAHUB_SYNC_PREFECT_DATABASE_URL` (`postgresql+asyncpg://...`), and set:

```yaml
global:
  infrahubSync:
    existingSecret: infrahub-sync
postgresql:
  enabled: false
prefect-server:
  externalDatabase:
    connectionString: ""
    existingSecret: infrahub-sync
    connectionStringSecretKey: INFRAHUB_SYNC_PREFECT_DATABASE_URL
```

When the chart creates the Secret from the `credentials` values, set
`prefect-server.externalDatabase.existingSecret` to `<release>-credentials`.

## Values of the Prefect server

Set the values of the `prefect-server` chart of Prefect under `prefect-server`. That chart cannot read
the other values of this chart, so some settings are in two places:

- **Sync image.** When you set `image.repository` or `image.tag`, set
  `prefect-server.global.prefect.image.repository` and
  `prefect-server.global.prefect.image.prefectTag` to the same repository and tag. The chart refuses
  to render when the two images differ.
- **Address of the bundled PostgreSQL.** When you change the name or the port of its Service, change
  `PGHOST` or `PGPORT` in `prefect-server.global.prefect.env`. Helm replaces a list as a whole, so copy
  the other entries of the default list too. The chart refuses to render when the address differs.
- **Environment variables.** Add yours to `prefect-server.server.env`, which leaves the default list of
  `prefect-server.global.prefect.env` in place.

A `helm upgrade` that changes `credentials.prefectAuthString` or `credentials.prefectPassword` does not
restart the Prefect server. Restart it yourself:

```bash
kubectl -n infrahub-sync rollout restart deployment/infrahub-sync-prefect-server
```

## Install example

```bash
kubectl -n infrahub-sync create secret generic infrahub-sync --from-env-file=.env

helm install infrahub-sync oci://registry.opsmill.io/opsmill/chart/infrahub-sync \
  --namespace infrahub-sync \
  --set global.infrahubSync.existingSecret=infrahub-sync \
  --set "imagePullSecrets[0].name=opsmill-registry" \
  --set "prefect-server.global.prefect.image.pullSecrets[0]=opsmill-registry" \
  --wait --wait-for-jobs --timeout 10m
```

With Helm 4, `--wait` alone does not wait for the bootstrap Job to complete. `--wait-for-jobs`
makes `helm install` return only after the Job is complete.

To send requests to the Sync API from your workstation, forward its port:

```bash
kubectl -n infrahub-sync port-forward svc/infrahub-sync-api 8000:8000
```

## Maintainers

| Name | Email | Url |
| ---- | ------ | --- |
| OpsMill |  | <https://github.com/opsmill> |

## Requirements

| Repository | Name | Version |
|------------|------|---------|
| https://prefecthq.github.io/prefect-helm | prefect-server | 2026.10.21032730 |
| oci://registry-1.docker.io/cloudpirates | postgresql(postgres) | 0.24.2 |

## Values

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| api | object | `{"affinity":{},"extraEnv":[],"nodeSelector":{},"podAnnotations":{},"podLabels":{},"replicaCount":1,"resources":{},"service":{"port":8000,"type":"ClusterIP"},"tolerations":[]}` | The Sync API |
| api.affinity | object | `{}` | Affinity rules |
| api.extraEnv | list | `[]` | Additional environment variables (a list of `env` entries) |
| api.nodeSelector | object | `{}` | Node selector |
| api.podAnnotations | object | `{}` | Pod annotations |
| api.podLabels | object | `{}` | Pod labels |
| api.replicaCount | int | `1` | Number of replicas. One is the only tested value |
| api.resources | object | `{}` | Resource requests and limits |
| api.service | object | `{"port":8000,"type":"ClusterIP"}` | Service of the Sync API |
| api.service.port | int | `8000` | Service port |
| api.service.type | string | `"ClusterIP"` | Service type |
| api.tolerations | list | `[]` | Tolerations |
| bootstrap | object | `{"affinity":{},"backoffLimit":6,"extraEnv":[],"nodeSelector":{},"podAnnotations":{},"podLabels":{},"resources":{},"tolerations":[]}` | The bootstrap Job |
| bootstrap.affinity | object | `{}` | Affinity rules |
| bootstrap.backoffLimit | int | `6` | Number of retries before the Job is marked failed |
| bootstrap.extraEnv | list | `[]` | Additional environment variables (a list of `env` entries) |
| bootstrap.nodeSelector | object | `{}` | Node selector |
| bootstrap.podAnnotations | object | `{}` | Pod annotations |
| bootstrap.podLabels | object | `{}` | Pod labels |
| bootstrap.resources | object | `{}` | Resource requests and limits |
| bootstrap.tolerations | list | `[]` | Tolerations |
| caCertificates | object | `{"certificates":{},"existingConfigMap":""}` | CA certificates, mounted read-only at `/etc/infrahub-sync/ca` in the Sync API, the worker and the bootstrap Job. Public certificates only: the image refuses to start when a file in the directory holds a private key |
| caCertificates.certificates | object | `{}` | File name to PEM content; the chart creates the ConfigMap |
| caCertificates.existingConfigMap | string | `""` | Name of an existing ConfigMap of `*.pem` or `*.crt` files |
| credentials | object | `{"adminAccountPassword":"","adminAccountToken":"","databaseUrl":"","encryptionKey":"","postgresAdminPassword":"","prefectAuthString":"","prefectDatabaseUrl":"","prefectPassword":"","productPassword":"","s3AccessKey":"","s3SecretKey":"","workerToken":""}` | Credentials of the deployment. Each key of the Secret is the variable name of the Compose `.env` file, so `kubectl create secret generic <name> --from-env-file=.env` creates it. The chart does not read these values when `global.infrahubSync.existingSecret` names an existing Secret |
| credentials.adminAccountPassword | string | `""` | `INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD`: the password of the `admin` account, given to the Sync API only. At least 12 characters. Required. The Sync API applies it at each start, so change it and restart the Sync API to reset the `admin` password |
| credentials.adminAccountToken | string | `""` | `INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN`: an API token of the `admin` account, given to the Sync API only. At least 16 characters, and it must not start with `ifs_pat_` or `ifs_ses_`. Optional: empty means the `admin` account has no token. The CLI presents it as `INFRAHUB_SYNC_API_TOKEN` |
| credentials.databaseUrl | string | `""` | `INFRAHUB_SYNC_DATABASE_URL`: the product database connection string. Required with an external PostgreSQL |
| credentials.encryptionKey | string | `""` | `INFRAHUB_SYNC_ENCRYPTION_KEY`: the key that encrypts the credentials stored in the Sync API, 32 bytes, base64-encoded, given to the Sync API only. Required. Generate one with `python -c "import base64,os;print(base64.b64encode(os.urandom(32)).decode())"`. Changing it is not supported, and losing it means entering every stored credential again: keep a copy |
| credentials.postgresAdminPassword | string | `""` | `INFRAHUB_SYNC_POSTGRES_ADMIN_PASSWORD`: the administrator password of the bundled PostgreSQL, required with it. PostgreSQL applies it only when it creates its volume |
| credentials.prefectAuthString | string | `""` | `INFRAHUB_SYNC_PREFECT_AUTH_STRING`: the Prefect API credential. Required |
| credentials.prefectDatabaseUrl | string | `""` | `INFRAHUB_SYNC_PREFECT_DATABASE_URL`: the Prefect database connection string. Required with an external PostgreSQL |
| credentials.prefectPassword | string | `""` | `INFRAHUB_SYNC_PREFECT_PASSWORD`: the password of the Prefect role. Required with the bundled PostgreSQL |
| credentials.productPassword | string | `""` | `INFRAHUB_SYNC_PRODUCT_PASSWORD`: the password of the product role. Required with the bundled PostgreSQL. It is used in a connection string, so it must be URL-safe |
| credentials.s3AccessKey | string | `""` | `INFRAHUB_SYNC_S3_ACCESS_KEY`: the object store access key. Required |
| credentials.s3SecretKey | string | `""` | `INFRAHUB_SYNC_S3_SECRET_KEY`: the object store secret key. Required |
| credentials.workerToken | string | `""` | `INFRAHUB_SYNC_WORKER_TOKEN`: the token of the `worker` account, given to the Sync API and the worker. The worker presents it to read the values of the stored credentials that a run names. Required. At least 16 characters, it must not start with `ifs_pat_` or `ifs_ses_`, and it must differ from `adminAccountToken` |
| fullnameOverride | string | `""` | Override the full name |
| gatewayApi | object | `{"enabled":false,"gateway":{"annotations":{},"className":"","enabled":false,"labels":{},"listeners":[],"name":""},"httpRoute":{"annotations":{},"extraRules":[],"hostnames":[],"labels":{},"name":"","parentRefs":[],"path":"/"}}` | Gateway API configuration for the Sync API. ref: https://gateway-api.sigs.k8s.io/ Mutually exclusive with `ingress`. |
| gatewayApi.enabled | bool | `false` | Whether to enable Gateway API HTTPRoute for the Sync API |
| gatewayApi.gateway.annotations | object | `{}` | Additional annotations for the Gateway resource |
| gatewayApi.gateway.className | string | `""` | GatewayClass name (required when gateway.enabled is true) |
| gatewayApi.gateway.enabled | bool | `false` | Whether to create a Gateway resource (most users reference an existing Gateway through httpRoute.parentRefs) |
| gatewayApi.gateway.labels | object | `{}` | Additional labels for the Gateway resource |
| gatewayApi.gateway.listeners | list | `[]` | Gateway listeners configuration. At least one is required when gateway.enabled is true |
| gatewayApi.gateway.name | string | `""` | Gateway resource name (defaults to "<fullname>-gateway") |
| gatewayApi.httpRoute.annotations | object | `{}` | Additional annotations for the HTTPRoute resource |
| gatewayApi.httpRoute.extraRules | list | `[]` | Additional HTTPRoute rules beyond the generated one |
| gatewayApi.httpRoute.hostnames | list | `[]` | Hostnames that this HTTPRoute should match |
| gatewayApi.httpRoute.labels | object | `{}` | Additional labels for the HTTPRoute resource |
| gatewayApi.httpRoute.name | string | `""` | HTTPRoute resource name (defaults to "<fullname>-httproute") |
| gatewayApi.httpRoute.parentRefs | list | `[]` | Parent Gateway references |
| gatewayApi.httpRoute.path | string | `"/"` | Path prefix for the default matching rule |
| global.infrahubSync.existingSecret | string | `""` | Name of an existing Secret that holds the credential keys. When set, the chart creates no Secret and reads none of the `credentials` values |
| image | object | `{"pullPolicy":"IfNotPresent","repository":"registry.opsmill.io/opsmill/infrahub-sync","tag":""}` | Sync image, used by the Sync API, the worker and the bootstrap Job. The Prefect server runs the same image: when you change it, change `prefect-server.global.prefect.image` too |
| image.pullPolicy | string | `"IfNotPresent"` | Image pull policy |
| image.repository | string | `"registry.opsmill.io/opsmill/infrahub-sync"` | Image repository |
| image.tag | string | `""` | Image tag, as a string: quote a numeric tag. Empty means the chart's `appVersion` |
| imagePullSecrets | list | `[]` | Image pull secrets, applied to every pod of the release except the PostgreSQL pod, which reads `postgresql.image.pullSecrets` |
| ingress | object | `{"annotations":{},"enabled":false,"extraHosts":[],"extraTls":[],"hostname":"","ingressClassName":"","path":"/","pathType":"Prefix","tls":false}` | Ingress for the Sync API. Mutually exclusive with `gatewayApi` |
| ingress.annotations | object | `{}` | Annotations to configure on the ingress |
| ingress.enabled | bool | `false` | Whether to enable Ingress for the Sync API |
| ingress.extraHosts | list | `[]` | Additional hosts to expose (each entry: hostname, path, pathType) |
| ingress.extraTls | list | `[]` | Additional TLS configuration entries (raw `tls` list items) |
| ingress.hostname | string | `""` | Hostname to configure for the ingress. Required when `ingress.enabled` is true |
| ingress.ingressClassName | string | `""` | IngressClass name to use |
| ingress.path | string | `"/"` | Path prefix under which the Sync API is exposed |
| ingress.pathType | string | `"Prefix"` | PathType for the ingress rule |
| ingress.tls | bool | `false` | Enable TLS for `hostname` using the secret "<fullname>-tls" |
| initContainer | object | `{"resources":{"limits":{"memory":"128Mi"},"requests":{"cpu":"10m","memory":"64Mi"}}}` | The init containers of the bootstrap Job: the waits for PostgreSQL, the object store and the Prefect server, and `ensure-databases` |
| initContainer.resources | object | `{"limits":{"memory":"128Mi"},"requests":{"cpu":"10m","memory":"64Mi"}}` | Resource requests and limits of each init container. A namespace with a ResourceQuota refuses a pod whose containers set none |
| nameOverride | string | `""` | Override the chart name |
| objectStore | object | `{"affinity":{},"enabled":true,"image":{"digest":"sha256:2636fc4155d9a7e41ff58cdb65ddd13ba9304e67184e13c25bc5cb34016269d7","repository":"pgsty/silo","tag":"RELEASE.2026-10-18T00-00-00Z"},"nodeSelector":{},"persistence":{"size":"10Gi","storageClass":""},"podAnnotations":{},"podLabels":{},"resources":{},"tolerations":[]}` | The bundled object store (Silo, a maintained build of the MinIO server, AGPLv3) |
| objectStore.affinity | object | `{}` | Affinity rules |
| objectStore.enabled | bool | `true` | Deploy the bundled object store. When false, set `s3.endpointUrl` to an S3-compatible store that refuses a `PutObject` with `If-None-Match: *` when the object exists |
| objectStore.image | object | `{"digest":"sha256:2636fc4155d9a7e41ff58cdb65ddd13ba9304e67184e13c25bc5cb34016269d7","repository":"pgsty/silo","tag":"RELEASE.2026-10-18T00-00-00Z"}` | Object store image, pinned by digest as in `docker-compose.yml` |
| objectStore.image.digest | string | `"sha256:2636fc4155d9a7e41ff58cdb65ddd13ba9304e67184e13c25bc5cb34016269d7"` | Image digest |
| objectStore.image.repository | string | `"pgsty/silo"` | Image repository |
| objectStore.image.tag | string | `"RELEASE.2026-10-18T00-00-00Z"` | Image tag, as a string: quote a numeric tag |
| objectStore.nodeSelector | object | `{}` | Node selector |
| objectStore.persistence | object | `{"size":"10Gi","storageClass":""}` | Persistent volume of the object store |
| objectStore.persistence.size | string | `"10Gi"` | Size of the volume claim |
| objectStore.persistence.storageClass | string | `""` | Storage class of the volume claim. Empty means the cluster default |
| objectStore.podAnnotations | object | `{}` | Pod annotations |
| objectStore.podLabels | object | `{}` | Pod labels |
| objectStore.resources | object | `{}` | Resource requests and limits |
| objectStore.tolerations | list | `[]` | Tolerations |
| podSecurityContext | object | `{"fsGroup":10001,"runAsGroup":10001,"runAsNonRoot":true,"runAsUser":10001,"seccompProfile":{"type":"RuntimeDefault"}}` | Pod security context of the Sync pods |
| postgresql | object | `{"affinity":{},"auth":{"existingSecret":"{{ include \"infrahub-sync.secretName\" . }}","secretKeys":{"adminPasswordKey":"INFRAHUB_SYNC_POSTGRES_ADMIN_PASSWORD"},"username":"postgres"},"containerSecurityContext":{"runAsGroup":70,"runAsUser":70},"enabled":true,"global":{"enableServiceLinks":false},"image":{"imagePullPolicy":"IfNotPresent","pullSecrets":[],"registry":"docker.io","repository":"postgres","tag":"16-alpine@sha256:cf78e76683b9ca8c5733cbbdce6c9262b45b6767934dd0a95e671f9a0fc20685"},"nodeSelector":{},"persistence":{"size":"10Gi","storageClass":""},"podAnnotations":{},"podLabels":{},"podSecurityContext":{"fsGroup":70,"fsGroupChangePolicy":"OnRootMismatch","runAsGroup":70,"runAsNonRoot":true,"runAsUser":70,"seccompProfile":{"type":"RuntimeDefault"}},"productDatabase":"infrahub_sync","productRole":"infrahub_sync","resources":{},"tolerations":[]}` | The bundled PostgreSQL, installed by the [CloudPirates `postgres` chart](https://github.com/CloudPirates-io/helm-charts/tree/main/charts/postgres) from the official `postgres` image. Every value of that chart can be set here. The `product` values below belong to this chart: the bootstrap Job creates this role and this database, and the role and the database `prefect` of the Prefect server |
| postgresql.affinity | object | `{}` | Affinity rules |
| postgresql.auth.existingSecret | string | `"{{ include \"infrahub-sync.secretName\" . }}"` | Name of the Secret that holds the administrator password, a template. The default is the Secret that holds the other credentials |
| postgresql.auth.secretKeys.adminPasswordKey | string | `"INFRAHUB_SYNC_POSTGRES_ADMIN_PASSWORD"` | Key of the Secret that holds the administrator password |
| postgresql.auth.username | string | `"postgres"` | Administrator role |
| postgresql.containerSecurityContext | object | `{"runAsGroup":70,"runAsUser":70}` | Container security context |
| postgresql.enabled | bool | `true` | Deploy the bundled PostgreSQL. When false, set `credentials.databaseUrl` and `credentials.prefectDatabaseUrl`, or provide them in the existing Secret, and set `prefect-server.externalDatabase` |
| postgresql.global.enableServiceLinks | bool | `false` | Give the PostgreSQL pod the service link variables of the namespace |
| postgresql.image.imagePullPolicy | string | `"IfNotPresent"` | Image pull policy |
| postgresql.image.pullSecrets | list | `[]` | Image pull secrets of the PostgreSQL pod, which does not read `imagePullSecrets` |
| postgresql.image.registry | string | `"docker.io"` | Image registry |
| postgresql.image.repository | string | `"postgres"` | Image repository |
| postgresql.image.tag | string | `"16-alpine@sha256:cf78e76683b9ca8c5733cbbdce6c9262b45b6767934dd0a95e671f9a0fc20685"` | Image tag and digest, the ones of the Infrahub Sync `docker-compose.yml`. A new major version does not read the data of the previous one |
| postgresql.nodeSelector | object | `{}` | Node selector |
| postgresql.persistence.size | string | `"10Gi"` | Size of the volume claim |
| postgresql.persistence.storageClass | string | `""` | Storage class of the volume claim. Empty means the cluster default |
| postgresql.podAnnotations | object | `{}` | Pod annotations |
| postgresql.podLabels | object | `{}` | Pod labels |
| postgresql.podSecurityContext | object | `{"fsGroup":70,"fsGroupChangePolicy":"OnRootMismatch","runAsGroup":70,"runAsNonRoot":true,"runAsUser":70,"seccompProfile":{"type":"RuntimeDefault"}}` | Pod security context. 70 is the `postgres` user of the Alpine image |
| postgresql.productDatabase | string | `"infrahub_sync"` | Product database |
| postgresql.productRole | string | `"infrahub_sync"` | Role that owns the product database |
| postgresql.resources | object | `{}` | Resource requests and limits |
| postgresql.tolerations | list | `[]` | Tolerations |
| prefect-server | object | `{"externalDatabase":{"connectionString":"postgresql+asyncpg://","connectionStringSecretKey":"","existingSecret":""},"fullnameOverride":"","global":{"prefect":{"env":[{"name":"PGHOST","value":"{{ .Release.Name }}-postgresql"},{"name":"PGPORT","value":"5432"},{"name":"PGUSER","value":"prefect"},{"name":"PGDATABASE","value":"prefect"},{"name":"PGPASSWORD","valueFrom":{"secretKeyRef":{"key":"INFRAHUB_SYNC_PREFECT_PASSWORD","name":"{{ include \"infrahub-sync.secretName\" . }}","optional":true}}},{"name":"PREFECT_SERVER_API_AUTH_STRING","valueFrom":{"secretKeyRef":{"key":"INFRAHUB_SYNC_PREFECT_AUTH_STRING","name":"{{ include \"infrahub-sync.secretName\" . }}"}}},{"name":"PREFECT_SERVER_ANALYTICS_ENABLED","value":"false"},{"name":"PREFECT_UI_ENABLED","value":"{{ .Values.server.uiConfig.enabled }}"},{"name":"PREFECT_HOME","value":"/home/prefect/.prefect"},{"name":"TMPDIR","value":"/tmp"}],"image":{"prefectTag":"3.0.0a8","pullPolicy":"IfNotPresent","pullSecrets":[],"repository":"registry.opsmill.io/opsmill/infrahub-sync"}}},"postgresql":{"enabled":false},"secret":{"create":false},"server":{"args":["uvicorn","--host","0.0.0.0","--port","4200","--factory","infrahub_sync.service.prefect_server:create_prefect_app"],"automountServiceAccountToken":false,"command":["/usr/bin/tini","-g","--"],"containerSecurityContext":{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]},"readOnlyRootFilesystem":true,"runAsNonRoot":true,"runAsUser":10001},"env":[],"podSecurityContext":{"fsGroup":10001,"runAsGroup":10001,"runAsNonRoot":true,"runAsUser":10001,"seccompProfile":{"type":"RuntimeDefault"}},"uiConfig":{"enabled":false,"prefectUiApiUrl":"http://127.0.0.1:4200/api"},"updateStrategy":{"type":"Recreate"}},"serviceAccount":{"create":false}}` | The Prefect server, installed by the [`prefect-server` chart of Prefect](https://github.com/PrefectHQ/prefect-helm/tree/main/charts/prefect-server) from the Sync image. Every value of that chart can be set here. It serves this release only: Infrahub Sync does not run its flows on the Prefect server of Infrahub |
| prefect-server.externalDatabase.connectionString | string | `"postgresql+asyncpg://"` | Connection string. The default holds no address, so the `PG*` entries give it. With `postgresql.enabled: false`, set it to an empty value and set the two values below |
| prefect-server.externalDatabase.connectionStringSecretKey | string | `""` | Key of that Secret, for example `INFRAHUB_SYNC_PREFECT_DATABASE_URL` |
| prefect-server.externalDatabase.existingSecret | string | `""` | Name of the Secret that holds the connection string of an external PostgreSQL |
| prefect-server.fullnameOverride | string | `""` | Empty names the Prefect server `<release>-prefect-server`. The chart of Prefect sets `prefect-server`: for a Service of that name, Kubernetes adds `PREFECT_SERVER_*` variables to the pods, and Prefect reads its settings from variables that start with `PREFECT_` |
| prefect-server.global.prefect.env | list | the PostgreSQL connection, the API credential and the settings of the Prefect server | Environment that the Prefect server needs. Add your own entries to `prefect-server.server.env`. asyncpg, the PostgreSQL client of Prefect, reads the address, the role, the password and the database from the `PG*` entries |
| prefect-server.global.prefect.image.prefectTag | string | `"3.0.0a8"` | Image tag, the same as `image.tag`, or as the chart's `appVersion` when that is empty |
| prefect-server.global.prefect.image.pullPolicy | string | `"IfNotPresent"` | Image pull policy |
| prefect-server.global.prefect.image.pullSecrets | list | `[]` | Names of the image pull secrets of the Prefect server, which does not read `imagePullSecrets` |
| prefect-server.global.prefect.image.repository | string | `"registry.opsmill.io/opsmill/infrahub-sync"` | Image repository, the same as `image.repository` |
| prefect-server.postgresql.enabled | bool | `false` | Deploy the Bitnami PostgreSQL of the `prefect-server` chart. This chart installs its own PostgreSQL |
| prefect-server.secret.create | bool | `false` | Create a Secret with a connection string, which this chart does not use |
| prefect-server.server.args | list | `["uvicorn","--host","0.0.0.0","--port","4200","--factory","infrahub_sync.service.prefect_server:create_prefect_app"]` | Arguments: the Prefect server application of the Sync image |
| prefect-server.server.automountServiceAccountToken | bool | `false` | Mount a service account token |
| prefect-server.server.command | list | `["/usr/bin/tini","-g","--"]` | Command: the `tini` of the Sync image |
| prefect-server.server.containerSecurityContext | object | `{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]},"readOnlyRootFilesystem":true,"runAsNonRoot":true,"runAsUser":10001}` | Container security context |
| prefect-server.server.env | list | `[]` | Additional environment variables (a list of `env` entries) |
| prefect-server.server.podSecurityContext | object | `{"fsGroup":10001,"runAsGroup":10001,"runAsNonRoot":true,"runAsUser":10001,"seccompProfile":{"type":"RuntimeDefault"}}` | Pod security context. 10001 is the user of the Sync image |
| prefect-server.server.uiConfig.enabled | bool | `false` | Serve the Prefect UI. This value belongs to this chart: the `PREFECT_UI_ENABLED` entry of `prefect-server.global.prefect.env` reads it |
| prefect-server.server.uiConfig.prefectUiApiUrl | string | `"http://127.0.0.1:4200/api"` | Prefect API address that the browser of a Prefect UI user calls |
| prefect-server.server.updateStrategy | object | `{"type":"Recreate"}` | Update strategy. The server migrates its database when it starts, so two servers never run at once |
| prefect-server.serviceAccount.create | bool | `false` | Create a service account for the Prefect server |
| proxy | object | `{"httpProxy":"","httpsProxy":"","noProxy":""}` | Proxy of the Sync API and the worker, for the adapter installs and for the calls of the runs. Empty values set no proxy variable |
| proxy.httpProxy | string | `""` | `HTTP_PROXY` and `http_proxy` |
| proxy.httpsProxy | string | `""` | `HTTPS_PROXY` and `https_proxy` |
| proxy.noProxy | string | `""` | `NO_PROXY` and `no_proxy`: hosts that the proxy must not carry, as a comma-separated list. The chart adds the Services of the release, `localhost` and `127.0.0.1`. Add the object store endpoint of `s3.endpointUrl`, and the sources and destinations that a run reaches directly |
| runtime | object | `{"extraIndexUrls":[],"indexUrl":"","netrcSecret":{"key":"netrc","name":""}}` | Where the Sync API and the worker install adapter versions from. Every adapter except the Infrahub adapter is installed from a Git repository, and its locked wheels from a package index. Set these values when the cluster cannot reach the public index, `https://pypi.org/simple/` |
| runtime.extraIndexUrls | list | `[]` | `INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS`: additional package indexes, in order. Each follows the rules of `indexUrl` |
| runtime.indexUrl | string | `""` | `INFRAHUB_SYNC_RUNTIME_INDEX_URL`: the main package index, an `https://` address with no user name, password, query or fragment. Empty means the public index |
| runtime.netrcSecret | object | `{"key":"netrc","name":""}` | A Secret that holds a `netrc` file with the user name and password of each index host. Any installed adapter can read the file: give it an account that can only read the index |
| runtime.netrcSecret.key | string | `"netrc"` | Key of the Secret that holds the file. The chart mounts it in the Sync API and the worker and sets `INFRAHUB_SYNC_RUNTIME_NETRC_FILE` to its path |
| runtime.netrcSecret.name | string | `""` | Name of the existing Secret. Empty means no `netrc` file |
| s3 | object | `{"addressingStyle":"","bucket":"infrahub-sync","endpointUrl":"","prefix":"infrahub-sync","region":"us-east-1"}` | S3 settings of the Sync processes |
| s3.addressingStyle | string | `""` | `INFRAHUB_SYNC_S3_ADDRESSING_STYLE`: `path` or `virtual`. Empty means `path` |
| s3.bucket | string | `"infrahub-sync"` | `INFRAHUB_SYNC_S3_BUCKET` |
| s3.endpointUrl | string | `""` | `INFRAHUB_SYNC_S3_ENDPOINT_URL`. Required when `objectStore.enabled` is false; refused when it is true |
| s3.prefix | string | `"infrahub-sync"` | `INFRAHUB_SYNC_S3_PREFIX` |
| s3.region | string | `"us-east-1"` | `INFRAHUB_SYNC_S3_REGION` |
| securityContext | object | `{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]},"readOnlyRootFilesystem":true}` | Container security context of the Sync containers |
| serviceAccount | object | `{"annotations":{},"create":true,"name":""}` | ServiceAccount configuration. No pod mounts its token |
| serviceAccount.annotations | object | `{}` | Annotations to add to the ServiceAccount |
| serviceAccount.create | bool | `true` | Create a ServiceAccount |
| serviceAccount.name | string | `""` | Name of the ServiceAccount (generated if empty) |
| settings | object | `{"automaticResume":false,"healthCheckTimeoutSeconds":3,"healthMinWorkers":1,"prefectUiUrl":"","runAdmissionTtlSeconds":300,"sessionIdleSeconds":"","workPool":"infrahub-sync","workerHeartbeatSeconds":10,"workerQuerySeconds":10}` | Settings of the Sync processes |
| settings.automaticResume | bool | `false` | `INFRAHUB_SYNC_AUTOMATIC_RESUME`, read by the Sync API only. When true, and a write ends as interrupted because Prefect reported its flow run as crashed or its worker stopped sending heartbeats, the Sync API runs `verify` on the run and resumes it without a person |
| settings.healthCheckTimeoutSeconds | int | `3` | `INFRAHUB_SYNC_HEALTH_CHECK_TIMEOUT`: the seconds that `GET /api/health` waits for each component, from 1 to 60 |
| settings.healthMinWorkers | int | `1` | `INFRAHUB_SYNC_HEALTH_MIN_WORKERS`: `GET /api/health` answers `503` when fewer workers than this number are live |
| settings.prefectUiUrl | string | `""` | `INFRAHUB_SYNC_PREFECT_UI_URL`: the Prefect UI address that run responses link to. Empty turns the link off |
| settings.runAdmissionTtlSeconds | int | `300` | `INFRAHUB_SYNC_RUN_ADMISSION_TTL_SECONDS` |
| settings.sessionIdleSeconds | string | `""` | `INFRAHUB_SYNC_SESSION_IDLE_SECONDS`: the period without activity, in seconds, after which a sign-in session of the Sync API ends. At least 60. Empty means the Sync API's default, 28800 |
| settings.workPool | string | `"infrahub-sync"` | `INFRAHUB_SYNC_SERVICE_WORK_POOL` and the worker's `--pool` |
| settings.workerHeartbeatSeconds | int | `10` | `PREFECT_WORKER_HEARTBEAT_SECONDS` |
| settings.workerQuerySeconds | int | `10` | `PREFECT_WORKER_QUERY_SECONDS` |
| waitTimeoutSeconds | int | `600` | How long the init containers of the bootstrap Job wait for PostgreSQL, the object store and the Prefect server before they fail, in seconds |
| worker | object | `{"adapters":{"persistence":{"enabled":false,"size":"5Gi","storageClass":""}},"affinity":{},"apiUrl":"","extraEnv":[],"nodeSelector":{},"podAnnotations":{},"podLabels":{},"replicaCount":1,"resources":{},"tolerations":[]}` | The workers, the pods of a StatefulSet |
| worker.adapters | object | `{"persistence":{"enabled":false,"size":"5Gi","storageClass":""}}` | The volume of the adapter versions that a worker installs, mounted at `/var/lib/infrahub-sync-unpack` without `noexec`, which `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` names. The worker loads compiled code from it. Each worker has its own volume, because the locks on the installed versions do not hold across nodes |
| worker.adapters.persistence.enabled | bool | `false` | Keep the installed versions of each worker on a volume claim of its own, so a restarted worker finds them. When false, the volume is an `emptyDir` and the worker installs the versions again after each restart. Kubernetes refuses to change this value, `size` or `storageClass` on an installed release: delete the worker StatefulSet, then upgrade |
| worker.adapters.persistence.size | string | `"5Gi"` | Size of each volume claim. One installed version is limited to 256 MiB by default |
| worker.adapters.persistence.storageClass | string | `""` | Storage class of the volume claims. Empty means the cluster default |
| worker.affinity | object | `{}` | Affinity rules |
| worker.apiUrl | string | `""` | `INFRAHUB_SYNC_API_URL`: the address at which the worker reaches the Sync API to read the values of stored credentials. Empty means the Sync API Service of the release, `http://<fullname>-api:<api.service.port>`, which is plain HTTP inside the cluster: the worker token and the credential values cross the pod network unencrypted. The worker also accepts an `https://` address, such as one served by a TLS proxy in front of the Sync API, and trusts the certificates of `caCertificates` |
| worker.extraEnv | list | `[]` | Additional environment variables (a list of `env` entries) |
| worker.nodeSelector | object | `{}` | Node selector |
| worker.podAnnotations | object | `{}` | Pod annotations |
| worker.podLabels | object | `{}` | Pod labels |
| worker.replicaCount | int | `1` | Number of workers. Each worker takes runs from the same work pool |
| worker.resources | object | `{}` | Resource requests and limits |
| worker.tolerations | list | `[]` | Tolerations |

----------------------------------------------
Autogenerated from chart metadata using [helm-docs v1.14.2](https://github.com/norwoodj/helm-docs/releases/v1.14.2)

For more detailed configuration and additional parameters, refer to the `values.yaml` file.
