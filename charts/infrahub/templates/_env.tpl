{{/*
Define default env variables if required.

Message bus: Infrahub defaults to the rabbitmq driver and the chart installs no
RabbitMQ, so INFRAHUB_BROKER_DRIVER=redis is set even when the bundled Valkey is
disabled. The address and the port of the message bus point at the bundled
Valkey, like those of the cache. A variable in the env map of the pod replaces
the value that the chart sets.
*/}}
{{- define "infrahub-helm.infrahubDemoData.defaultEnv" -}}
{{- if not .Values.infrahubDemoData.env.KUBERNETES_CLUSTER_DOMAIN }}
- name: KUBERNETES_CLUSTER_DOMAIN
  value: {{ quote .Values.global.kubernetesClusterDomain }}
{{- end }}
{{- if not .Values.infrahubDemoData.env.INFRAHUB_ADDRESS }}
- name: INFRAHUB_ADDRESS
  value: http://{{ include "infrahub-helm.fullname" . }}-infrahub-server:8000
{{- end }}
{{- if not .Values.infrahubDemoData.env.INFRAHUB_INTERNAL_ADDRESS }}
- name: INFRAHUB_INTERNAL_ADDRESS
  value: "http://{{ include "infrahub-helm.fullname" . }}-infrahub-server:8000"
{{- end }}
{{- if and (not .Values.infrahubDemoData.env.INFRAHUB_DB_ADDRESS) .Values.neo4j.enabled }}
- name: INFRAHUB_DB_ADDRESS
  value: "{{ include "neo4j.fullname" .Subcharts.neo4j }}"
{{- end }}
{{- if and (not .Values.infrahubDemoData.env.INFRAHUB_DB_PORT) .Values.neo4j.enabled }}
- name: INFRAHUB_DB_PORT
  value: "{{ .Values.neo4j.services.neo4j.ports.bolt.port }}"
{{- end }}
{{- if not .Values.infrahubDemoData.env.INFRAHUB_BROKER_DRIVER }}
- name: INFRAHUB_BROKER_DRIVER
  value: "redis"
{{- end }}
{{- if and (not .Values.infrahubDemoData.env.INFRAHUB_BROKER_ADDRESS) .Values.valkey.enabled }}
- name: INFRAHUB_BROKER_ADDRESS
  value: "{{ include "valkey.fullname" .Subcharts.valkey }}"
{{- end }}
{{- if and (not .Values.infrahubDemoData.env.INFRAHUB_BROKER_PORT) .Values.valkey.enabled }}
- name: INFRAHUB_BROKER_PORT
  value: "{{ .Values.valkey.service.port }}"
{{- end }}
{{- if and (not .Values.infrahubDemoData.env.INFRAHUB_CACHE_ADDRESS) .Values.valkey.enabled }}
- name: INFRAHUB_CACHE_ADDRESS
  value: "{{ include "valkey.fullname" .Subcharts.valkey }}"
{{- end }}
{{- if and (not .Values.infrahubDemoData.env.INFRAHUB_CACHE_PORT) .Values.valkey.enabled }}
- name: INFRAHUB_CACHE_PORT
  value: "{{ .Values.valkey.service.port }}"
{{- end }}
{{- end }}

{{/*
Environment variables that the chart computes for a container that runs the Infrahub image:
the addresses of the services of the release and the settings of the task manager.
The API server, the task workers and the upgrade job get this list. A variable that the given map
sets is left out, so the map replaces it.
Usage: {{ include "infrahub-helm.infrahub.defaultEnv" (dict "root" $ "env" $env) }}
*/}}
{{- define "infrahub-helm.infrahub.defaultEnv" -}}
{{- $root := .root -}}
{{- $env := .env -}}
{{- if not $env.KUBERNETES_CLUSTER_DOMAIN }}
- name: KUBERNETES_CLUSTER_DOMAIN
  value: {{ quote $root.Values.global.kubernetesClusterDomain }}
{{- end }}
{{- if not $env.INFRAHUB_ADDRESS }}
- name: INFRAHUB_ADDRESS
  value: http://{{ include "infrahub-helm.fullname" $root }}-infrahub-server:8000
{{- end }}
{{- if not $env.INFRAHUB_INTERNAL_ADDRESS }}
- name: INFRAHUB_INTERNAL_ADDRESS
  value: "http://{{ include "infrahub-helm.fullname" $root }}-infrahub-server:8000"
{{- end }}
{{- if and (not $env.INFRAHUB_DB_ADDRESS) $root.Values.neo4j.enabled }}
- name: INFRAHUB_DB_ADDRESS
  value: "{{ include "neo4j.fullname" $root.Subcharts.neo4j }}"
{{- end }}
{{- if and (not $env.INFRAHUB_DB_PORT) $root.Values.neo4j.enabled }}
- name: INFRAHUB_DB_PORT
  value: "{{ $root.Values.neo4j.services.neo4j.ports.bolt.port }}"
{{- end }}
{{- if not $env.INFRAHUB_BROKER_DRIVER }}
- name: INFRAHUB_BROKER_DRIVER
  value: "redis"
{{- end }}
{{- if and (not $env.INFRAHUB_BROKER_ADDRESS) $root.Values.valkey.enabled }}
- name: INFRAHUB_BROKER_ADDRESS
  value: "{{ include "valkey.fullname" $root.Subcharts.valkey }}"
{{- end }}
{{- if and (not $env.INFRAHUB_BROKER_PORT) $root.Values.valkey.enabled }}
- name: INFRAHUB_BROKER_PORT
  value: "{{ $root.Values.valkey.service.port }}"
{{- end }}
{{- if and (not $env.INFRAHUB_CACHE_ADDRESS) $root.Values.valkey.enabled }}
- name: INFRAHUB_CACHE_ADDRESS
  value: "{{ include "valkey.fullname" $root.Subcharts.valkey }}"
{{- end }}
{{- if not $env.INFRAHUB_CACHE_PORT }}
- name: INFRAHUB_CACHE_PORT
  value: "{{ ternary $root.Values.valkey.service.port 6379 $root.Values.valkey.enabled }}"
{{- end }}
{{- $prefectServer := index $root.Values "prefect-server" -}}
{{- if and (not $env.INFRAHUB_WORKFLOW_ADDRESS) $prefectServer.enabled }}
- name: INFRAHUB_WORKFLOW_ADDRESS
  value: {{ include "common.names.fullname" (index $root.Subcharts "prefect-server") | quote }}
{{- end }}
{{- if and (not $env.INFRAHUB_WORKFLOW_PORT) $prefectServer.enabled }}
- name: INFRAHUB_WORKFLOW_PORT
  value: {{ $prefectServer.service.port | quote }}
{{- end }}
{{- if and (not $env.INFRAHUB_TASK_MANAGER_DISTRIBUTED) $prefectServer.enabled $prefectServer.backgroundServices.runAsSeparateDeployment }}
- name: INFRAHUB_TASK_MANAGER_DISTRIBUTED
  value: "true"
{{- end }}
{{- end }}

{{/*
Environment variables of the given map, as a list for a container.
A token or a secret key that has no value is left out, so that it can come from a Secret.
Usage: {{ include "infrahub-helm.infrahub.env" $env }}
*/}}
{{- define "infrahub-helm.infrahub.env" -}}
{{- range $key, $value := . }}
{{- if or $value (not (or (eq $key "INFRAHUB_INITIAL_ADMIN_TOKEN") (eq $key "INFRAHUB_INITIAL_AGENT_TOKEN") (eq $key "INFRAHUB_SECURITY_SECRET_KEY") (eq $key "INFRAHUB_API_TOKEN"))) }}
- name: {{ $key }}
  value: {{ $value | quote }}
{{- end }}
{{- end }}
{{- end }}

{{/*
The `envFrom` field of a container, for the Secrets named in the given list.
An empty name is left out, and a Secret named twice appears once.
When two Secrets hold the same variable, Kubernetes uses the value of the later one.
Usage: {{ include "infrahub-helm.infrahub.envFrom" (list "first-secret" "second-secret") }}
*/}}
{{- define "infrahub-helm.infrahub.envFrom" -}}
{{- with (compact . | uniq) }}
envFrom:
{{- range . }}
  - secretRef:
      name: {{ . }}
{{- end }}
{{- end }}
{{- end }}

{{/* Infrahub ignores case in variable names. Reuse matching entries and reject conflicts. */}}
{{- define "infrahub-helm.licenseAgreementEnv" -}}
{{- $name := "INFRAHUB_LICENSE_AGREEMENT" -}}
{{- $value := .root.Values.licenseAgreement -}}
{{- $found := false -}}
{{- range $source := list (dict "envKey" "global.env" "env" .root.Values.global.env) (dict "envKey" .envKey "env" .env) }}
{{- range $key, $current := $source.env }}
{{- if eq (upper $key) $name }}
{{- $found = true }}
{{- if and $value (ne (toString $current) (toString $value)) }}
{{- fail (printf "licenseAgreement and %s.%s set different values. Remove %s from %s and set only licenseAgreement." $source.envKey $key $key $source.envKey) }}
{{- end }}
{{- end }}
{{- end }}
{{- end }}
{{- if and $value (not $found) }}
- name: {{ $name }}
  value: {{ $value | toString | quote }}
{{- end }}
{{- end }}

{{- define "infrahub-helm.emma.defaultEnv" -}}
{{- if not .Values.emma.env.INFRAHUB_ADDRESS }}
- name: INFRAHUB_ADDRESS
  value: http://{{ include "infrahub-helm.fullname" . }}-infrahub-server:8000
{{- end }}
{{- end }}

{{/*
Tracing env vars emitted onto server and task-worker pods when either
.Values.global.tracing.enabled is set, or the infrahub-observability
subchart is enabled together with its bundled Tempo collector. The latter
implies tracing on only because that stack ships Tempo — when observability
and its tempo subchart are both enabled and tracing.endpoint is unset, the
endpoint defaults to "<release>-tempo:4317".

Disabling the bundled Tempo (infrahub-observability.tempo.enabled: false)
stops these env vars from being injected unless global.tracing.enabled is
set explicitly. This lets you run the rest of the observability stack (e.g.
just the Prefect exporter) while exporting traces to an external OTLP
collector — or to none at all — without server and task-worker pods
endlessly retrying a non-existent <release>-tempo endpoint.

The INFRAHUB_TRACE_* names match upstream TraceSettings (env_prefix
INFRAHUB_TRACE_) in backend/infrahub/config.py.

The OTEL_EXPORTER_OTLP_* names are the OpenTelemetry SDK's standard env
vars. They're emitted because upstream infrahub's create_tracer_provider()
constructs the OTLP gRPC exporter without forwarding the `insecure` setting
from INFRAHUB_TRACE_INSECURE — meaning the gRPC client defaults to TLS and
fails the handshake against a plaintext OTLP collector. Setting
OTEL_EXPORTER_OTLP_INSECURE makes the OTel SDK itself honour the setting.
*/}}
{{- define "infrahub-helm.tracingEnv" -}}
{{- $obs := index .Values "infrahub-observability" -}}
{{- $obsTempoEnabled := and $obs.enabled (dig "tempo" "enabled" true $obs) -}}
{{- if or .Values.global.tracing.enabled $obsTempoEnabled }}
{{- $endpoint := .Values.global.tracing.endpoint -}}
{{- if and (not $endpoint) $obsTempoEnabled -}}
{{- $endpoint = printf "%s-tempo:4317" .Release.Name -}}
{{- end }}
- name: INFRAHUB_TRACE_ENABLE
  value: "true"
- name: INFRAHUB_TRACE_INSECURE
  value: {{ .Values.global.tracing.insecure | quote }}
- name: INFRAHUB_TRACE_EXPORTER_TYPE
  value: "otlp"
- name: INFRAHUB_TRACE_EXPORTER_PROTOCOL
  value: {{ .Values.global.tracing.protocol | quote }}
- name: INFRAHUB_TRACE_EXPORTER_ENDPOINT
  value: {{ $endpoint | quote }}
- name: OTEL_EXPORTER_OTLP_INSECURE
  value: {{ .Values.global.tracing.insecure | quote }}
- name: OTEL_EXPORTER_OTLP_TRACES_INSECURE
  value: {{ .Values.global.tracing.insecure | quote }}
{{- end }}
{{- end }}

{{/* Render the image, environment and Secret references for the API server or task worker. */}}
{{- define "infrahub-helm.workloadContainer" -}}
{{- $root := .root -}}
{{- $container := index $root.Values .role .role -}}
{{- $path := printf "%s.%s" .role .role -}}
{{- if and $container.envFromExistingSecret $container.envFromExistingSecrets }}
  {{- fail (printf "%s.envFromExistingSecret and %s.envFromExistingSecrets are mutually exclusive. Please use envFromExistingSecrets (envFromExistingSecret is deprecated)." $path $path) }}
{{- end }}
{{- $env := mergeOverwrite (dict) (deepCopy ($root.Values.global.env | default dict)) (deepCopy ($container.env | default dict)) }}
env:
  {{- include "infrahub-helm.infrahub.defaultEnv" (dict "root" $root "env" $env) | nindent 2 }}
  {{- with include "infrahub-helm.licenseAgreementEnv" (dict "root" $root "env" $container.env "envKey" (printf "%s.env" $path)) | trim }}{{ . | nindent 2 }}{{- end }}
  {{- include "infrahub-helm.tracingEnv" $root | nindent 2 }}
  {{- include "infrahub-helm.infrahub.env" $env | nindent 2 }}
{{- include "infrahub-helm.infrahub.envFrom" (concat ($root.Values.global.envFromExistingSecrets | default list) (list $container.envFromExistingSecret) ($container.envFromExistingSecrets | default list)) }}
image: {{ default $root.Values.global.imageRegistry $container.imageRegistry }}/{{ $root.Values.global.infrahubRepository }}:{{ include "infrahub-helm.infrahubImageTag" $root }}
imagePullPolicy: {{ default $root.Values.global.imagePullPolicy $container.imagePullPolicy }}
{{- end }}
