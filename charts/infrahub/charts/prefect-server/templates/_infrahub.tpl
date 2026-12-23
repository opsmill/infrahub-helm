{{/*
Templates of Infrahub. This file is not part of the upstream chart.
*/}}

{{/*
Image of the task manager. It is the image that the pods of Infrahub run, unless
`global.prefect.image` names another repository or another tag.
*/}}
{{- define "infrahub.taskManager.image" -}}
{{- $image := .Values.global.prefect.image -}}
{{- $repository := $image.repository | default (printf "%s/%s" ($image.registry | default .Values.global.imageRegistry) .Values.global.infrahubRepository) -}}
{{- printf "%s:%s" $repository ($image.prefectTag | default (include "infrahub-helm.infrahubImageTag" .)) -}}
{{- end -}}

{{/*
The `imagePullSecrets` field of a pod: `global.prefect.image.pullSecrets`, or the Secrets of
`global.imagePullSecrets` when that list is empty.
*/}}
{{- define "infrahub.taskManager.imagePullSecrets" -}}
{{- if .Values.global.prefect.image.pullSecrets -}}
imagePullSecrets:
{{- range .Values.global.prefect.image.pullSecrets }}
  - name: {{ . }}
{{- end }}
{{- else if .Values.global.imagePullSecrets -}}
imagePullSecrets: {{- toYaml .Values.global.imagePullSecrets | nindent 2 }}
{{- end }}
{{- end -}}

{{/*
Settings of Infrahub that the pods of the task manager need, as a YAML map: the values that this
chart computes, and `global.env`, which replaces them. The cache server is the one that the
infrahub chart installs, with the name `cache`.
*/}}
{{- define "infrahub.taskManager.settings" -}}
{{- $cache := dict "Release" .Release "Values" dict "Chart" (dict "Name" "cache") -}}
{{- $settings := dict
      "INFRAHUB_WORKFLOW_ADDRESS" (include "common.names.fullname" .)
      "INFRAHUB_WORKFLOW_PORT" (toString .Values.service.port)
      "INFRAHUB_CACHE_ADDRESS" (include "common.names.fullname" $cache)
      "INFRAHUB_CACHE_PORT" "6379"
      "PREFECT_UI_SERVE_BASE" "/"
-}}
{{- /* The image sets this directory to /prom_shared, which the user of the pod cannot write. */ -}}
{{- $_ := set $settings "PROMETHEUS_MULTIPROC_DIR" "/tmp" -}}
{{- if .Values.backgroundServices.runAsSeparateDeployment -}}
{{- $_ := set $settings "INFRAHUB_TASK_MANAGER_DISTRIBUTED" "true" -}}
{{- end -}}
{{- range $name, $value := .Values.global.env -}}
{{- if or $value (not (hasKey $settings $name)) -}}
{{- $_ := set $settings $name (ternary "" (toString $value) (kindIs "invalid" $value)) -}}
{{- end -}}
{{- end -}}
{{- toYaml $settings -}}
{{- end -}}

{{/*
The settings above as `env` entries of a container. A name that `global.prefect.env` or the given
`env` of the container also sets is left out, because a container cannot set a variable twice.
Usage: {{ include "infrahub.taskManager.env" (list . .Values.server.env) }}
*/}}
{{- define "infrahub.taskManager.env" -}}
{{- $context := index . 0 -}}
{{- $settings := include "infrahub.taskManager.settings" $context | fromYaml -}}
{{- range concat ($context.Values.global.prefect.env | default list) (index . 1 | default list) -}}
{{- $_ := unset $settings .name -}}
{{- end -}}
{{- include "infrahub-helm.infrahub.env" $settings -}}
{{- end -}}

{{/*
The Secrets of `global.envFromExistingSecrets`, as `envFrom` entries of a container.
*/}}
{{- define "infrahub.taskManager.envFrom" -}}
{{- range compact (.Values.global.envFromExistingSecrets | default list) | uniq }}
- secretRef:
    name: {{ . }}
{{- end }}
{{- end -}}

{{/*
"true" when `backgroundServices.messaging.redis` names no server. Infrahub then connects the task
manager to its own cache server.
*/}}
{{- define "infrahub.taskManager.usesCacheServer" -}}
{{- $redis := .Values.backgroundServices.messaging.redis -}}
{{- if not (or .Values.redis.enabled $redis.host $redis.url $redis.existingSecretUrlKey) -}}true{{- end -}}
{{- end -}}

{{/*
Variables that select another database of the cache server of Infrahub. Infrahub builds the
connection to database 1 itself, so the result is empty for that database.
*/}}
{{- define "infrahub.taskManager.cacheServerDatabase" -}}
{{- $redis := .Values.backgroundServices.messaging.redis -}}
{{- if ne (toString $redis.db) "1" }}
{{- $settings := include "infrahub.taskManager.settings" . | fromYaml }}
- name: PREFECT_REDIS_MESSAGING_HOST
  value: {{ $settings.INFRAHUB_CACHE_ADDRESS | quote }}
- name: PREFECT_REDIS_MESSAGING_PORT
  value: {{ $settings.INFRAHUB_CACHE_PORT | quote }}
- name: PREFECT_REDIS_MESSAGING_SSL
  value: {{ $settings.INFRAHUB_CACHE_TLS_ENABLED | default "false" | quote }}
- name: PREFECT_REDIS_MESSAGING_DB
  value: {{ $redis.db | quote }}
{{- with $redis.username | default $settings.INFRAHUB_CACHE_USERNAME }}
- name: PREFECT_REDIS_MESSAGING_USERNAME
  value: {{ . | quote }}
{{- end }}
{{- if $redis.existingSecret }}
- name: PREFECT_REDIS_MESSAGING_PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ $redis.existingSecret }}
      key: {{ $redis.existingSecretPasswordKey | default "redis-password" }}
{{- else }}
{{- with $redis.password | default $settings.INFRAHUB_CACHE_PASSWORD }}
- name: PREFECT_REDIS_MESSAGING_PASSWORD
  value: {{ . | quote }}
{{- end }}
{{- end }}
{{- end }}
{{- end -}}

{{/*
Stops the installation when `backgroundServices.messaging.redis` describes a server without naming
it. A user name, a password or a Secret for the cache server of Infrahub is valid when the values
select another database of that server.
*/}}
{{- define "infrahub.taskManager.validateMessaging" -}}
{{- $redis := .Values.backgroundServices.messaging.redis -}}
{{- if and .Values.backgroundServices.runAsSeparateDeployment (include "infrahub.taskManager.usesCacheServer" .) -}}
{{- $credentials := or $redis.username $redis.password $redis.existingSecret -}}
{{- $isDefaultDatabase := eq (toString $redis.db) "1" -}}
{{- if or $redis.ssl (ne (toString $redis.port) "6379") (and $credentials $isDefaultDatabase) -}}
{{- fail "backgroundServices.messaging.redis sets a port, a user name, a password, a Secret or TLS, but no host. Set backgroundServices.messaging.redis.host, or remove these values to use the cache server of Infrahub." -}}
{{- end -}}
{{- if and (not $isDefaultDatabase) (get (.Values.global.env | default dict) "INFRAHUB_CACHE_URL") -}}
{{- fail "INFRAHUB_CACHE_URL gives the cache server of Infrahub as a URL, so backgroundServices.messaging.redis.db cannot select another database of that server. Remove this value to use database 1, or set backgroundServices.messaging.redis.url to the URL of the server with the database number that you need." -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/*
Host of the PostgreSQL database that the `postgres` chart installs.
*/}}
{{- define "infrahub.taskManager.database.host" -}}
{{- printf "%s.%s" (include "postgres.fullname" .Subcharts.postgres) (include "cloudpirates.namespace" .Subcharts.postgres) -}}
{{- end -}}

{{/*
Account of the task manager in that database: the user of `postgres.customUser`, or the superuser
of `postgres.auth` when `postgres.customUser.name` is empty.
*/}}
{{- define "infrahub.taskManager.database.username" -}}
{{- $user := .Values.postgres.customUser | default dict -}}
{{- $user.name | default (include "postgres.username" .Subcharts.postgres) -}}
{{- end -}}

{{- define "infrahub.taskManager.database.password" -}}
{{- $user := .Values.postgres.customUser | default dict -}}
{{- if $user.name -}}
{{- $user.password | required ".Values.postgres.customUser.password is required." -}}
{{- else -}}
{{- .Values.postgres.auth.password | required ".Values.postgres.auth.password is required." -}}
{{- end -}}
{{- end -}}

{{- define "infrahub.taskManager.database.name" -}}
{{- $user := .Values.postgres.customUser | default dict -}}
{{- if $user.name -}}
{{- $user.database | default $user.name -}}
{{- else -}}
{{- include "postgres.database" .Subcharts.postgres -}}
{{- end -}}
{{- end -}}

{{- define "infrahub.taskManager.database.existingSecret" -}}
{{- $user := .Values.postgres.customUser | default dict -}}
{{- if or $user.name $user.existingSecret -}}
{{- $user.existingSecret -}}
{{- else -}}
{{- .Values.postgres.auth.existingSecret -}}
{{- end -}}
{{- end -}}

{{/*
Stop when the values hold settings of the Bitnami PostgreSQL chart, which this chart no longer
installs. A database that these settings turn off would otherwise be installed again.
*/}}
{{- define "infrahub.taskManager.validateDatabase" -}}
{{- if .Values.postgresql -}}
{{- fail "The values hold the key `prefect-server.postgresql` (`infrahub.prefect-server.postgresql` in the infrahub-enterprise chart), which this chart no longer reads: from version 6.0.0 of the infrahub chart, the task manager database is PostgreSQL 18 from the CloudPirates chart, under `prefect-server.postgres`. Move the settings to `prefect-server.postgres`, then remove `prefect-server.postgresql`. The upgrade does not move the data of a persistent database. The README of the infrahub chart lists the new keys and the steps, under \"Upgrading from a chart version before 6.0.0\"." -}}
{{- end -}}
{{- end -}}
