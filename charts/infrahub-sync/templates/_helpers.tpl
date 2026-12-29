{{/*
Expand the name of the chart.
*/}}
{{- define "infrahub-sync.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
We truncate at 63 chars because some Kubernetes name fields are limited to this (by the DNS naming spec).
If release name contains chart name it will be used as a full name.
*/}}
{{- define "infrahub-sync.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Name of one component's resources: "<fullname>-<component>".
Argument: (dict "context" $ "component" "api")
*/}}
{{- define "infrahub-sync.componentName" -}}
{{- printf "%s-%s" (include "infrahub-sync.fullname" .context) .component | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Name of the HTTPRoute that routes to the Sync API.
*/}}
{{- define "infrahub-sync.httproute.name" -}}
{{- if .Values.gatewayApi.httpRoute.name -}}
  {{- .Values.gatewayApi.httpRoute.name -}}
{{- else -}}
  {{- printf "%s-httproute" (include "infrahub-sync.fullname" .) -}}
{{- end -}}
{{- end -}}

{{/*
Name of the Gateway the chart creates when gatewayApi.gateway.enabled is true.
*/}}
{{- define "infrahub-sync.gateway.name" -}}
{{- if .Values.gatewayApi.gateway.name -}}
  {{- .Values.gatewayApi.gateway.name -}}
{{- else -}}
  {{- printf "%s-gateway" (include "infrahub-sync.fullname" .) -}}
{{- end -}}
{{- end -}}

{{/*
Create chart name and version as used by the chart label.
*/}}
{{- define "infrahub-sync.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Common labels.
Argument: (dict "context" $ "component" "api"); "component" may be left out.
*/}}
{{- define "infrahub-sync.labels" -}}
helm.sh/chart: {{ include "infrahub-sync.chart" .context }}
{{ include "infrahub-sync.selectorLabels" . }}
{{- if .context.Chart.AppVersion }}
app.kubernetes.io/version: {{ .context.Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .context.Release.Service }}
{{- end }}

{{/*
Selector labels.
Argument: (dict "context" $ "component" "api"); "component" may be left out.
*/}}
{{- define "infrahub-sync.selectorLabels" -}}
app.kubernetes.io/name: {{ include "infrahub-sync.name" .context }}
app.kubernetes.io/instance: {{ .context.Release.Name }}
{{- with .component }}
app.kubernetes.io/component: {{ . }}
{{- end }}
{{- end }}

{{/*
Create the name of the service account to use
*/}}
{{- define "infrahub-sync.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "infrahub-sync.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{/*
The first three items of every Sync container command. tini is the image's entrypoint, and a
Kubernetes `command` replaces the entrypoint, so the chart names it again, as the infrahub chart
does for its Prefect server. tini runs as PID 1: it passes SIGTERM on to the whole process group
(`-g`), so the worker and the child process of each run receive it, and it collects orphaned
processes. Without it the command is PID 1, which the kernel sends no signal it has no handler for.
*/}}
{{- define "infrahub-sync.tini" -}}
- /usr/bin/tini
- -g
- --
{{- end -}}

{{/*
The Sync image: "repository:tag", the tag defaulting to the chart's appVersion.
*/}}
{{- define "infrahub-sync.image" -}}
{{- $tag := .Values.image.tag | default .Chart.AppVersion }}
{{- printf "%s:%s" (toString .Values.image.repository) (toString $tag) }}
{{- end }}

{{/*
An image pinned by digest: "repository:tag@digest".
Argument: an image block, for example .Values.objectStore.image
*/}}
{{- define "infrahub-sync.digestImage" -}}
{{- printf "%s:%s@%s" (toString .repository) (toString .tag) (toString .digest) }}
{{- end }}

{{/*
Name of the Secret that holds the credentials: the existing Secret, or "<fullname>".
*/}}
{{- define "infrahub-sync.secretName" -}}
{{- if .Values.credentials.existingSecret }}
{{- .Values.credentials.existingSecret }}
{{- else }}
{{- include "infrahub-sync.fullname" . }}
{{- end }}
{{- end }}

{{/*
Name of the CA ConfigMap: the existing ConfigMap, or "<fullname>-ca". Empty when no CA value is set.
*/}}
{{- define "infrahub-sync.caConfigMapName" -}}
{{- if .Values.caCertificates.existingConfigMap }}
{{- .Values.caCertificates.existingConfigMap }}
{{- else if .Values.caCertificates.certificates }}
{{- printf "%s-ca" (include "infrahub-sync.fullname" .) }}
{{- end }}
{{- end }}

{{/*
The bundled PostgreSQL, installed by the `postgres` dependency under the alias `postgresql`. These
helpers read the dependency's own helpers with the dependency's own values, so a changed
`postgresql.fullnameOverride`, `postgresql.service.port`, `postgresql.image` or `postgresql.auth`
value applies to every client too. Use them only when `postgresql.enabled` is true.
*/}}
{{- define "infrahub-sync.postgresql.host" -}}
{{- include "postgres.fullname" .Subcharts.postgresql }}
{{- end }}

{{- define "infrahub-sync.postgresql.address" -}}
{{- printf "%s:%v" (include "infrahub-sync.postgresql.host" .) .Values.postgresql.service.port }}
{{- end }}

{{- define "infrahub-sync.postgresql.image" -}}
{{- include "postgres.image" .Subcharts.postgresql }}
{{- end }}

{{- define "infrahub-sync.postgresql.adminRole" -}}
{{- include "postgres.username" .Subcharts.postgresql }}
{{- end }}

{{/*
Name of the Secret that holds the PostgreSQL administrator password. A dependency cannot read the
values of this chart, so its default, in `postgresql.auth.existingSecret`, is built from the
release name only. The chart creates that Secret when `credentials.existingSecret` is empty.
*/}}
{{- define "infrahub-sync.postgresql.adminSecretName" -}}
{{- include "postgres.secretName" .Subcharts.postgresql }}
{{- end }}

{{- define "infrahub-sync.postgresql.defaultAdminSecretName" -}}
{{- printf "%s-postgresql-admin" .Release.Name }}
{{- end }}

{{/*
True (non-empty) when `postgresql.auth.existingSecret` keeps its default.
*/}}
{{- define "infrahub-sync.postgresql.usesDefaultAdminSecret" -}}
{{- if .Values.postgresql.enabled }}
{{- if eq (include "infrahub-sync.postgresql.adminSecretName" .) (include "infrahub-sync.postgresql.defaultAdminSecretName" .) }}true{{- end }}
{{- end }}
{{- end }}

{{/*
Name of the ConfigMap that holds the script of the `ensure-databases` init container.
*/}}
{{- define "infrahub-sync.databasesConfigMapName" -}}
{{- include "infrahub-sync.componentName" (dict "context" . "component" "databases") }}
{{- end }}

{{/*
An env entry read from one key of the credentials Secret.
Argument: (dict "context" $ "name" "PREFECT_API_AUTH_STRING" "key" "INFRAHUB_SYNC_PREFECT_AUTH_STRING")
*/}}
{{- define "infrahub-sync.env.secretRef" -}}
- name: {{ .name }}
  valueFrom:
    secretKeyRef:
      name: {{ include "infrahub-sync.secretName" .context }}
      key: {{ .key }}
{{- end }}

{{/*
The Prefect server's API address.
*/}}
{{- define "infrahub-sync.prefectApiUrl" -}}
{{- printf "http://%s:4200/api" (include "infrahub-sync.componentName" (dict "context" . "component" "prefect-server")) }}
{{- end }}

{{/*
The Prefect client environment: the API address and the API credential.
*/}}
{{- define "infrahub-sync.env.prefectClient" -}}
- name: PREFECT_API_URL
  value: {{ include "infrahub-sync.prefectApiUrl" . | quote }}
{{ include "infrahub-sync.env.secretRef" (dict "context" . "name" "PREFECT_API_AUTH_STRING" "key" "INFRAHUB_SYNC_PREFECT_AUTH_STRING") }}
{{- end }}

{{/*
Everything a Sync process needs to reach its durable state: the `x-sync-storage` anchor of
docker-compose.yml, as an env list. The Sync API, the worker and the bootstrap Job get the same
endpoints. No entry holds a credential value: credentials come from secretKeyRef, and the bundled
PostgreSQL connection string expands the password variable defined just before it. An optional
setting that is not set is left out, because the image refuses an empty one.
*/}}
{{- define "infrahub-sync.env.storage" -}}
{{- if .Values.postgresql.enabled }}
{{ include "infrahub-sync.env.secretRef" (dict "context" . "name" "INFRAHUB_SYNC_PRODUCT_PASSWORD" "key" "INFRAHUB_SYNC_PRODUCT_PASSWORD") }}
- name: INFRAHUB_SYNC_DATABASE_URL
  value: {{ printf "postgresql://%s:$(INFRAHUB_SYNC_PRODUCT_PASSWORD)@%s/%s" .Values.postgresql.productRole (include "infrahub-sync.postgresql.address" .) .Values.postgresql.productDatabase | quote }}
{{- else }}
{{ include "infrahub-sync.env.secretRef" (dict "context" . "name" "INFRAHUB_SYNC_DATABASE_URL" "key" "INFRAHUB_SYNC_DATABASE_URL") }}
{{- end }}
{{- with .Values.s3.bucket }}
- name: INFRAHUB_SYNC_S3_BUCKET
  value: {{ . | toString | quote }}
{{- end }}
{{- with .Values.s3.prefix }}
- name: INFRAHUB_SYNC_S3_PREFIX
  value: {{ . | toString | quote }}
{{- end }}
{{- if .Values.objectStore.enabled }}
- name: INFRAHUB_SYNC_S3_ENDPOINT_URL
  value: {{ printf "http://%s:9000" (include "infrahub-sync.componentName" (dict "context" . "component" "object-store")) | quote }}
- name: INFRAHUB_SYNC_S3_ADDRESSING_STYLE
  value: "path"
{{- else }}
{{- with .Values.s3.endpointUrl }}
- name: INFRAHUB_SYNC_S3_ENDPOINT_URL
  value: {{ . | toString | quote }}
{{- end }}
{{- with .Values.s3.addressingStyle }}
- name: INFRAHUB_SYNC_S3_ADDRESSING_STYLE
  value: {{ . | toString | quote }}
{{- end }}
{{- end }}
{{- with .Values.s3.region }}
- name: INFRAHUB_SYNC_S3_REGION
  value: {{ . | toString | quote }}
{{- end }}
{{ include "infrahub-sync.env.secretRef" (dict "context" . "name" "AWS_ACCESS_KEY_ID" "key" "INFRAHUB_SYNC_S3_ACCESS_KEY") }}
{{ include "infrahub-sync.env.secretRef" (dict "context" . "name" "AWS_SECRET_ACCESS_KEY" "key" "INFRAHUB_SYNC_S3_SECRET_KEY") }}
- name: INFRAHUB_SYNC_SERVICE_WORK_POOL
  value: {{ .Values.settings.workPool | toString | quote }}
{{ include "infrahub-sync.env.prefectClient" . }}
{{- end }}

{{/*
True (non-empty) when a CA value is set.
*/}}
{{- define "infrahub-sync.ca.enabled" -}}
{{- if or .Values.caCertificates.existingConfigMap .Values.caCertificates.certificates }}true{{- end }}
{{- end }}

{{/*
The CA directory variable, only when a CA value is set. Renders nothing otherwise.
*/}}
{{- define "infrahub-sync.env.ca" -}}
{{- if include "infrahub-sync.ca.enabled" . }}
- name: INFRAHUB_SYNC_CA_DIRECTORY
  value: "/etc/infrahub-sync/ca"
{{- end }}
{{- end }}

{{/*
The CA ConfigMap volume, only when a CA value is set. Renders nothing otherwise.
*/}}
{{- define "infrahub-sync.volumes.ca" -}}
{{- if include "infrahub-sync.ca.enabled" . }}
- name: ca-certificates
  configMap:
    name: {{ include "infrahub-sync.caConfigMapName" . }}
{{- end }}
{{- end }}

{{/*
The read-only CA mount, only when a CA value is set. Renders nothing otherwise.
*/}}
{{- define "infrahub-sync.mounts.ca" -}}
{{- if include "infrahub-sync.ca.enabled" . }}
- name: ca-certificates
  mountPath: /etc/infrahub-sync/ca
  readOnly: true
{{- end }}
{{- end }}

{{/*
The image's three writable roots, memory-backed and private to the pod (the `x-sync-scratch`
tmpfs mounts of docker-compose.yml).
*/}}
{{- define "infrahub-sync.volumes.scratch" -}}
- name: scratch-home
  emptyDir:
    medium: Memory
- name: scratch-prefect
  emptyDir:
    medium: Memory
- name: scratch-tmp
  emptyDir:
    medium: Memory
{{- end }}

{{/*
Where adapter versions are installed from, and the proxy, for the Sync API and the worker. Renders
nothing for a value that is empty.
*/}}
{{- define "infrahub-sync.env.runtime" -}}
{{- with .Values.runtime.indexUrl }}
- name: INFRAHUB_SYNC_RUNTIME_INDEX_URL
  value: {{ . | quote }}
{{- end }}
{{- with .Values.runtime.extraIndexUrls }}
- name: INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS
  value: {{ join " " . | quote }}
{{- end }}
{{- if .Values.runtime.netrcSecret.name }}
- name: INFRAHUB_SYNC_RUNTIME_NETRC_FILE
  value: {{ printf "/etc/infrahub-sync/netrc/%s" .Values.runtime.netrcSecret.key | quote }}
{{- end }}
{{- if or .Values.proxy.httpProxy .Values.proxy.httpsProxy }}
{{- $internal := list
  (include "infrahub-sync.componentName" (dict "context" . "component" "api"))
  (include "infrahub-sync.componentName" (dict "context" . "component" "prefect-server"))
  (include "infrahub-sync.componentName" (dict "context" . "component" "object-store"))
  ".svc" ".cluster.local" "localhost" "127.0.0.1" }}
{{- if .Values.postgresql.enabled }}
{{- $internal = prepend $internal (include "infrahub-sync.postgresql.host" .) }}
{{- end }}
{{- $noProxy := join "," (concat (compact (list .Values.proxy.noProxy)) $internal) }}
{{- range $name := list "HTTP_PROXY" "http_proxy" }}
- name: {{ $name }}
  value: {{ $.Values.proxy.httpProxy | quote }}
{{- end }}
{{- range $name := list "HTTPS_PROXY" "https_proxy" }}
- name: {{ $name }}
  value: {{ $.Values.proxy.httpsProxy | quote }}
{{- end }}
{{- range $name := list "NO_PROXY" "no_proxy" }}
- name: {{ $name }}
  value: {{ $noProxy | quote }}
{{- end }}
{{- end }}
{{- end }}

{{/*
The `netrc` Secret volume and its read-only mount, only when `runtime.netrcSecret.name` is set.
*/}}
{{- define "infrahub-sync.volumes.netrc" -}}
{{- if .Values.runtime.netrcSecret.name }}
- name: runtime-netrc
  secret:
    secretName: {{ .Values.runtime.netrcSecret.name | quote }}
    defaultMode: 0440
{{- end }}
{{- end }}

{{- define "infrahub-sync.mounts.netrc" -}}
{{- if .Values.runtime.netrcSecret.name }}
- name: runtime-netrc
  mountPath: /etc/infrahub-sync/netrc
  readOnly: true
{{- end }}
{{- end }}

{{- define "infrahub-sync.mounts.scratch" -}}
- name: scratch-home
  mountPath: /var/lib/infrahub-sync
- name: scratch-prefect
  mountPath: /var/lib/infrahub-sync/prefect
- name: scratch-tmp
  mountPath: /tmp/infrahub-sync
{{- end }}

{{/*
Resource requests and limits of every init container. Renders nothing when the value is empty.
*/}}
{{- define "infrahub-sync.initContainer.resources" -}}
{{- with .Values.initContainer.resources }}
resources:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}

{{/*
An init container from the Sync image that waits until an HTTP endpoint answers with a success
status. It runs under tini, so it stops at once on SIGTERM.
Argument: (dict "context" $ "name" "wait-for-prefect" "url" "http://..." "what" "the Prefect server")
*/}}
{{- define "infrahub-sync.initContainer.waitForHttp" -}}
{{- $ := .context }}
- name: {{ .name }}
  image: {{ include "infrahub-sync.image" $ | quote }}
  imagePullPolicy: {{ $.Values.image.pullPolicy }}
  securityContext:
    {{- toYaml $.Values.securityContext | nindent 4 }}
  command:
    {{- include "infrahub-sync.tini" $ | nindent 4 }}
    - python
    - -c
    - |
      import sys
      import time

      import httpx

      URL = sys.argv[1]
      TIMEOUT = float(sys.argv[2])
      WHAT = sys.argv[3]
      start = time.monotonic()
      print(f"waiting for {URL}", flush=True)
      while True:
          try:
              httpx.get(URL, timeout=5).raise_for_status()
              print(f"{WHAT} is healthy after {time.monotonic() - start:.0f}s", flush=True)
              sys.exit(0)
          except httpx.HTTPError:
              pass
          if time.monotonic() - start >= TIMEOUT:
              print(f"{WHAT} is not healthy after {time.monotonic() - start:.0f}s", file=sys.stderr, flush=True)
              sys.exit(1)
          time.sleep(5)
    - {{ .url | quote }}
    - {{ $.Values.waitTimeoutSeconds | int | toString | quote }}
    - {{ .what | quote }}
  {{- include "infrahub-sync.initContainer.resources" $ | nindent 2 }}
  volumeMounts:
    {{- include "infrahub-sync.mounts.scratch" $ | nindent 4 }}
{{- end }}

{{/*
Init container of the bootstrap Job: waits until the Prefect server answers its health probe,
which Prefect leaves open without the API credential.
*/}}
{{- define "infrahub-sync.initContainer.waitForPrefect" -}}
{{- include "infrahub-sync.initContainer.waitForHttp" (dict "context" . "name" "wait-for-prefect" "url" (printf "%s/health" (include "infrahub-sync.prefectApiUrl" .)) "what" "the Prefect server") }}
{{- end }}

{{/*
Init container of the bootstrap Job, with the bundled object store only: waits until the object
store answers its readiness endpoint, as `sync-bootstrap` waits for `object-store` in Compose.
*/}}
{{- define "infrahub-sync.initContainer.waitForObjectStore" -}}
{{- $url := printf "http://%s:9000/minio/health/ready" (include "infrahub-sync.componentName" (dict "context" . "component" "object-store")) }}
{{- include "infrahub-sync.initContainer.waitForHttp" (dict "context" . "name" "wait-for-object-store" "url" $url "what" "the object store") }}
{{- end }}

{{/*
Init container of the bootstrap Job, with the bundled PostgreSQL only: waits until PostgreSQL
accepts connections. It runs `pg_isready` from the PostgreSQL image and needs no credential. The
shell is the container's first process, so it traps SIGTERM to stop.
*/}}
{{- define "infrahub-sync.initContainer.waitForPostgresql" -}}
- name: wait-for-postgresql
  image: {{ include "infrahub-sync.postgresql.image" . | quote }}
  imagePullPolicy: {{ .Values.postgresql.image.imagePullPolicy }}
  securityContext:
    {{- toYaml .Values.securityContext | nindent 4 }}
  command:
    - /bin/sh
    - -ec
    - |
      trap 'exit 143' TERM
      host="$1"
      port="$2"
      timeout="$3"
      role="$4"
      waited=0
      echo "waiting for PostgreSQL at ${host}:${port}"
      # The user has no passwd entry in this image, so pg_isready needs a role name to try.
      until pg_isready -q -h "$host" -p "$port" -U "$role" -d "$role"; do
        if [ "$waited" -ge "$timeout" ]; then
          echo "PostgreSQL is not ready after ${waited}s" >&2
          exit 1
        fi
        sleep 5
        waited=$((waited + 5))
      done
      echo "PostgreSQL is ready after ${waited}s"
    - wait-for-postgresql
    - {{ include "infrahub-sync.postgresql.host" . | quote }}
    - {{ .Values.postgresql.service.port | toString | quote }}
    - {{ .Values.waitTimeoutSeconds | int | toString | quote }}
    - {{ include "infrahub-sync.postgresql.adminRole" . | quote }}
  {{- include "infrahub-sync.initContainer.resources" . | nindent 2 }}
{{- end }}

{{/*
Init container of the Prefect server, with the bundled PostgreSQL only: waits until the Prefect
role can log in to the Prefect database. The `ensure-databases` init container of the bootstrap Job
creates both, before that Job waits for the Prefect server.
*/}}
{{- define "infrahub-sync.initContainer.waitForPrefectDatabase" -}}
- name: wait-for-prefect-database
  image: {{ include "infrahub-sync.postgresql.image" . | quote }}
  imagePullPolicy: {{ .Values.postgresql.image.imagePullPolicy }}
  securityContext:
    {{- toYaml .Values.securityContext | nindent 4 }}
  command:
    - /bin/sh
    - -ec
    - |
      trap 'exit 143' TERM
      timeout="$1"
      waited=0
      echo "waiting for the database ${PGDATABASE} at ${PGHOST}:${PGPORT}"
      until error="$(psql --no-psqlrc --quiet --command='SELECT 1' 2>&1 >/dev/null)"; do
        if [ "$waited" -ge "$timeout" ]; then
          echo "the database is not ready after ${waited}s: ${error}" >&2
          exit 1
        fi
        sleep 5
        waited=$((waited + 5))
      done
      echo "the database is ready after ${waited}s"
    - wait-for-prefect-database
    - {{ .Values.waitTimeoutSeconds | int | toString | quote }}
  env:
    - name: PGHOST
      value: {{ include "infrahub-sync.postgresql.host" . | quote }}
    - name: PGPORT
      value: {{ .Values.postgresql.service.port | toString | quote }}
    - name: PGCONNECT_TIMEOUT
      value: "5"
    - name: PGUSER
      value: {{ .Values.postgresql.prefectRole | quote }}
    - name: PGDATABASE
      value: {{ .Values.postgresql.prefectDatabase | quote }}
    {{- include "infrahub-sync.env.secretRef" (dict "context" . "name" "PGPASSWORD" "key" "INFRAHUB_SYNC_PREFECT_PASSWORD") | nindent 4 }}
  {{- include "infrahub-sync.initContainer.resources" . | nindent 2 }}
{{- end }}

{{/*
Init container of the bootstrap Job, with the bundled PostgreSQL only: creates the product and
Prefect roles and databases as the administrator, as the `db-bootstrap` service of
docker-compose.yml does on every start. The script creates a role or a database only when it is
missing, so it is safe to repeat, and a renamed role or database is created by the next Job.
*/}}
{{- define "infrahub-sync.initContainer.ensureDatabases" -}}
{{- $pg := .Values.postgresql }}
{{- $adminRole := include "infrahub-sync.postgresql.adminRole" . }}
- name: ensure-databases
  image: {{ include "infrahub-sync.postgresql.image" . | quote }}
  imagePullPolicy: {{ $pg.image.imagePullPolicy }}
  securityContext:
    {{- toYaml .Values.securityContext | nindent 4 }}
  command:
    - /bin/sh
    - /scripts/databases.sh
  env:
    - name: PGHOST
      value: {{ include "infrahub-sync.postgresql.host" . | quote }}
    - name: PGPORT
      value: {{ $pg.service.port | toString | quote }}
    - name: PGUSER
      value: {{ $adminRole | quote }}
    - name: PGDATABASE
      value: {{ include "postgres.database" .Subcharts.postgresql | quote }}
    - name: PGPASSWORD
      valueFrom:
        secretKeyRef:
          name: {{ include "infrahub-sync.postgresql.adminSecretName" . }}
          key: {{ include "postgres.adminPasswordKey" .Subcharts.postgresql }}
    - name: INFRAHUB_SYNC_PRODUCT_DATABASE
      value: {{ $pg.productDatabase | quote }}
    - name: INFRAHUB_SYNC_PRODUCT_ROLE
      value: {{ $pg.productRole | quote }}
    {{- include "infrahub-sync.env.secretRef" (dict "context" . "name" "INFRAHUB_SYNC_PRODUCT_PASSWORD" "key" "INFRAHUB_SYNC_PRODUCT_PASSWORD") | nindent 4 }}
    - name: INFRAHUB_SYNC_PREFECT_DATABASE
      value: {{ $pg.prefectDatabase | quote }}
    - name: INFRAHUB_SYNC_PREFECT_ROLE
      value: {{ $pg.prefectRole | quote }}
    {{- include "infrahub-sync.env.secretRef" (dict "context" . "name" "INFRAHUB_SYNC_PREFECT_PASSWORD" "key" "INFRAHUB_SYNC_PREFECT_PASSWORD") | nindent 4 }}
    # The script's here-documents need a writable temporary directory.
    - name: TMPDIR
      value: /tmp
  {{- include "infrahub-sync.initContainer.resources" . | nindent 2 }}
  volumeMounts:
    - name: databases-script
      mountPath: /scripts
      readOnly: true
    - name: ensure-databases-tmp
      mountPath: /tmp
{{- end }}

{{/*
The volumes of the `ensure-databases` init container.
*/}}
{{- define "infrahub-sync.volumes.ensureDatabases" -}}
- name: databases-script
  configMap:
    name: {{ include "infrahub-sync.databasesConfigMapName" . }}
    defaultMode: 0555
- name: ensure-databases-tmp
  emptyDir:
    medium: Memory
{{- end }}

{{/*
The `data` of the credentials Secret: one key per credential value that is set. The key names
are the variable names of the Compose `.env` file. The PostgreSQL administrator password has a
Secret of its own, which the `postgres` dependency reads.
*/}}
{{- define "infrahub-sync.secret.data" -}}
{{- $keys := dict
  "INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD" .Values.credentials.adminAccountPassword
  "INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN" .Values.credentials.adminAccountToken
  "INFRAHUB_SYNC_PREFECT_AUTH_STRING" .Values.credentials.prefectAuthString
  "INFRAHUB_SYNC_S3_ACCESS_KEY" .Values.credentials.s3AccessKey
  "INFRAHUB_SYNC_S3_SECRET_KEY" .Values.credentials.s3SecretKey
  "INFRAHUB_SYNC_PRODUCT_PASSWORD" .Values.credentials.productPassword
  "INFRAHUB_SYNC_PREFECT_PASSWORD" .Values.credentials.prefectPassword
  "INFRAHUB_SYNC_DATABASE_URL" .Values.credentials.databaseUrl
  "INFRAHUB_SYNC_PREFECT_DATABASE_URL" .Values.credentials.prefectDatabaseUrl
  "INFRAHUB_SYNC_ENCRYPTION_KEY" .Values.credentials.encryptionKey
  "INFRAHUB_SYNC_WORKER_TOKEN" .Values.credentials.workerToken
}}
{{- range $key := keys $keys | sortAlpha }}
{{- with get $keys $key }}
{{ $key }}: {{ . | toString | b64enc | quote }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Checksums of the Secret and ConfigMaps that the chart creates, over their content only (not
their labels, so a chart version change alone does not change them). Each is empty when the
chart does not create that resource.
*/}}
{{- define "infrahub-sync.checksum.secret" -}}
{{- if not .Values.credentials.existingSecret }}
{{- include "infrahub-sync.secret.data" . | sha256sum }}
{{- end }}
{{- end }}

{{- define "infrahub-sync.checksum.ca" -}}
{{- if and .Values.caCertificates.certificates (not .Values.caCertificates.existingConfigMap) }}
{{- toJson .Values.caCertificates.certificates | sha256sum }}
{{- end }}
{{- end }}

{{/*
Pod annotations of the Sync API and the worker, which restart them when the credentials Secret
or the CA ConfigMap that the chart creates changes.
*/}}
{{- define "infrahub-sync.checksums" -}}
checksum/secret: {{ include "infrahub-sync.checksum.secret" . | quote }}
checksum/ca: {{ include "infrahub-sync.checksum.ca" . | quote }}
{{- end }}

{{/*
Suffix of the bootstrap Job name: the first 8 characters of a SHA-256 over what the bootstrap
reads. That is the image reference, its environment (no entry of which holds a credential
value), its extra environment, and the checksums of the credentials Secret and the CA ConfigMap.
The release revision is not part of it, so an upgrade that changes none of these keeps the Job.

A Job's pod template cannot be changed after creation, so every other value that enters the
Job's pod template is part of the hash too: the `bootstrap` block (resources, scheduling, pod
annotations and labels, extra environment), the pull policy and pull secrets, the security
contexts, the service account, the CA ConfigMap name, the wait timeout, the init container
resources, whether the bundled object store runs, and, with the bundled PostgreSQL, the init
containers that wait for it and create the roles and databases, and the administrator password. The
chart version is part of it too, because a new chart version can change the Job's template itself.
A change to one of them gives a new Job instead of a patch that Kubernetes refuses.
*/}}
{{- define "infrahub-sync.bootstrapHash" -}}
{{- $inputs := list
  (include "infrahub-sync.image" .)
  (include "infrahub-sync.env.storage" .)
  (include "infrahub-sync.env.ca" .)
  (toJson .Values.bootstrap)
  (toString .Values.image.pullPolicy)
  (toJson .Values.imagePullSecrets)
  (toJson .Values.podSecurityContext)
  (toJson .Values.securityContext)
  (include "infrahub-sync.serviceAccountName" .)
  (toString .Values.waitTimeoutSeconds)
  (include "infrahub-sync.caConfigMapName" .)
  (toString .Chart.Version)
  (include "infrahub-sync.checksum.secret" .)
  (include "infrahub-sync.checksum.ca" .)
  (toJson .Values.initContainer)
  (toString .Values.objectStore.enabled)
}}
{{- if .Values.postgresql.enabled }}
{{- $inputs = concat $inputs (list
  (include "infrahub-sync.initContainer.waitForPostgresql" .)
  (include "infrahub-sync.initContainer.ensureDatabases" .)
  (.Values.credentials.postgresAdminPassword | toString | sha256sum)
) }}
{{- end }}
{{- join "\n" $inputs | sha256sum | trunc 8 }}
{{- end }}

{{/*
The pod-level fields that every pod of the release shares: the service account (whose token is
never mounted), no service link variables, the pull secrets, and the component's scheduling
values.
Argument: (dict "context" $ "values" .Values.api)
*/}}
{{- define "infrahub-sync.pod.common" -}}
serviceAccountName: {{ include "infrahub-sync.serviceAccountName" .context }}
automountServiceAccountToken: false
enableServiceLinks: false
{{- with .context.Values.imagePullSecrets }}
imagePullSecrets:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- with .values.nodeSelector }}
nodeSelector:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- with .values.tolerations }}
tolerations:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- with .values.affinity }}
affinity:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}

{{/*
The address at which the worker reaches the Sync API: `worker.apiUrl`, or the Sync API Service
of the release.
*/}}
{{- define "infrahub-sync.workerApiUrl" -}}
{{- if .Values.worker.apiUrl }}
{{- .Values.worker.apiUrl | toString }}
{{- else }}
{{- printf "http://%s:%v" (include "infrahub-sync.componentName" (dict "context" . "component" "api")) .Values.api.service.port }}
{{- end }}
{{- end }}
