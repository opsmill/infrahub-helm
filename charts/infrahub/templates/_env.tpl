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

{{- define "infrahub-helm.infrahubServer.defaultEnv" -}}
{{- if not .Values.infrahubServer.infrahubServer.env.KUBERNETES_CLUSTER_DOMAIN }}
- name: KUBERNETES_CLUSTER_DOMAIN
  value: {{ quote .Values.global.kubernetesClusterDomain }}
{{- end }}
{{- if not .Values.infrahubServer.infrahubServer.env.INFRAHUB_ADDRESS }}
- name: INFRAHUB_ADDRESS
  value: http://{{ include "infrahub-helm.fullname" . }}-infrahub-server:8000
{{- end }}
{{- if not .Values.infrahubServer.infrahubServer.env.INFRAHUB_INTERNAL_ADDRESS }}
- name: INFRAHUB_INTERNAL_ADDRESS
  value: "http://{{ include "infrahub-helm.fullname" . }}-infrahub-server:8000"
{{- end }}
{{- if and (not .Values.infrahubServer.infrahubServer.env.INFRAHUB_DB_ADDRESS) .Values.neo4j.enabled }}
- name: INFRAHUB_DB_ADDRESS
  value: "{{ include "neo4j.fullname" .Subcharts.neo4j }}"
{{- end }}
{{- if and (not .Values.infrahubServer.infrahubServer.env.INFRAHUB_DB_PORT) .Values.neo4j.enabled }}
- name: INFRAHUB_DB_PORT
  value: "{{ .Values.neo4j.services.neo4j.ports.bolt.port }}"
{{- end }}
{{- if not .Values.infrahubServer.infrahubServer.env.INFRAHUB_BROKER_DRIVER }}
- name: INFRAHUB_BROKER_DRIVER
  value: "redis"
{{- end }}
{{- if and (not .Values.infrahubServer.infrahubServer.env.INFRAHUB_BROKER_ADDRESS) .Values.valkey.enabled }}
- name: INFRAHUB_BROKER_ADDRESS
  value: "{{ include "valkey.fullname" .Subcharts.valkey }}"
{{- end }}
{{- if and (not .Values.infrahubServer.infrahubServer.env.INFRAHUB_BROKER_PORT) .Values.valkey.enabled }}
- name: INFRAHUB_BROKER_PORT
  value: "{{ .Values.valkey.service.port }}"
{{- end }}
{{- if and (not .Values.infrahubServer.infrahubServer.env.INFRAHUB_CACHE_ADDRESS) .Values.valkey.enabled }}
- name: INFRAHUB_CACHE_ADDRESS
  value: "{{ include "valkey.fullname" .Subcharts.valkey }}"
{{- end }}
{{- if and (not .Values.infrahubServer.infrahubServer.env.INFRAHUB_CACHE_PORT) .Values.valkey.enabled }}
- name: INFRAHUB_CACHE_PORT
  value: "{{ .Values.valkey.service.port }}"
{{- end }}
{{- end }}

{{- define "infrahub-helm.infrahubTaskWorker.defaultEnv" -}}
{{- if not .Values.infrahubTaskWorker.infrahubTaskWorker.env.KUBERNETES_CLUSTER_DOMAIN }}
- name: KUBERNETES_CLUSTER_DOMAIN
  value: {{ quote .Values.global.kubernetesClusterDomain }}
{{- end }}
{{- if not .Values.infrahubTaskWorker.infrahubTaskWorker.env.INFRAHUB_ADDRESS }}
- name: INFRAHUB_ADDRESS
  value: http://{{ include "infrahub-helm.fullname" . }}-infrahub-server:8000
{{- end }}
{{- if not .Values.infrahubTaskWorker.infrahubTaskWorker.env.INFRAHUB_INTERNAL_ADDRESS }}
- name: INFRAHUB_INTERNAL_ADDRESS
  value: "http://{{ include "infrahub-helm.fullname" . }}-infrahub-server:8000"
{{- end }}
{{- if and (not .Values.infrahubTaskWorker.infrahubTaskWorker.env.INFRAHUB_DB_ADDRESS) .Values.neo4j.enabled }}
- name: INFRAHUB_DB_ADDRESS
  value: "{{ include "neo4j.fullname" .Subcharts.neo4j }}"
{{- end }}
{{- if and (not .Values.infrahubTaskWorker.infrahubTaskWorker.env.INFRAHUB_DB_PORT) .Values.neo4j.enabled }}
- name: INFRAHUB_DB_PORT
  value: "{{ .Values.neo4j.services.neo4j.ports.bolt.port }}"
{{- end }}
{{- if not .Values.infrahubTaskWorker.infrahubTaskWorker.env.INFRAHUB_BROKER_DRIVER }}
- name: INFRAHUB_BROKER_DRIVER
  value: "redis"
{{- end }}
{{- if and (not .Values.infrahubTaskWorker.infrahubTaskWorker.env.INFRAHUB_BROKER_ADDRESS) .Values.valkey.enabled }}
- name: INFRAHUB_BROKER_ADDRESS
  value: "{{ include "valkey.fullname" .Subcharts.valkey }}"
{{- end }}
{{- if and (not .Values.infrahubTaskWorker.infrahubTaskWorker.env.INFRAHUB_BROKER_PORT) .Values.valkey.enabled }}
- name: INFRAHUB_BROKER_PORT
  value: "{{ .Values.valkey.service.port }}"
{{- end }}
{{- if and (not .Values.infrahubTaskWorker.infrahubTaskWorker.env.INFRAHUB_CACHE_ADDRESS) .Values.valkey.enabled }}
- name: INFRAHUB_CACHE_ADDRESS
  value: "{{ include "valkey.fullname" .Subcharts.valkey }}"
{{- end }}
{{- if and (not .Values.infrahubTaskWorker.infrahubTaskWorker.env.INFRAHUB_CACHE_PORT) .Values.valkey.enabled }}
- name: INFRAHUB_CACHE_PORT
  value: "{{ .Values.valkey.service.port }}"
{{- end }}
{{- end }}

{{/*
Environment variable that carries the acceptance of the Infrahub license
agreement, set from .Values.licenseAgreement. Infrahub Enterprise refuses to
start without an accepted value; Infrahub Community ignores the variable.
The API server, the task workers and the upgrade job all include this
template, so the variable name is defined once, here.

Nothing is emitted when the value is empty, or when the container's own `env`
map (passed as "env") already sets the variable to the same value, so the list
never holds the same name twice. When that map sets it to another value, the
render fails: otherwise the pods would receive a value that no check has read.
Infrahub reads its settings regardless of the case of the variable name, so the
keys of that map are compared without case.

Usage: include "infrahub-helm.licenseAgreementEnv" (dict "root" . "env" <container env map> "envKey" <path of that map>)
*/}}
{{- define "infrahub-helm.licenseAgreementEnv" -}}
{{- $name := "INFRAHUB_LICENSE_AGREEMENT" -}}
{{- $value := .root.Values.licenseAgreement -}}
{{- $env := .env | default dict -}}
{{- $found := false -}}
{{- range $key := keys $env | sortAlpha }}
{{- if eq (upper $key) $name }}
{{- $found = true }}
{{- if and $value (ne (toString (get $env $key)) (toString $value)) }}
{{- fail (printf "licenseAgreement and %s.%s set different values. Remove %s from %s and set only licenseAgreement." $.envKey $key $key $.envKey) }}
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

{{/* Keep the image, environment and Secret references identical for a workload and its upgrade checks. */}}
{{- define "infrahub-helm.workloadContainer" -}}
{{- $root := .root -}}
{{- $container := index $root.Values .role .role -}}
{{- $path := printf "%s.%s" .role .role -}}
{{- if and $container.envFromExistingSecret $container.envFromExistingSecrets }}
  {{- fail (printf "%s.envFromExistingSecret and %s.envFromExistingSecrets are mutually exclusive. Please use envFromExistingSecrets (envFromExistingSecret is deprecated)." $path $path) }}
{{- end }}
env:
  {{- include (printf "infrahub-helm.%s.defaultEnv" .role) $root | nindent 2 }}
  {{- with include "infrahub-helm.licenseAgreementEnv" (dict "root" $root "env" $container.env "envKey" (printf "%s.env" $path)) | trim }}{{ . | nindent 2 }}{{- end }}
  {{- include "infrahub-helm.tracingEnv" $root | nindent 2 }}
  {{- range $key, $value := $container.env }}
  {{- if or $value (not (has $key (list "INFRAHUB_INITIAL_ADMIN_TOKEN" "INFRAHUB_INITIAL_AGENT_TOKEN" "INFRAHUB_SECURITY_SECRET_KEY" "INFRAHUB_API_TOKEN"))) }}
  - name: {{ $key }}
    value: {{ $value | quote }}
  {{- end }}
  {{- end }}
{{- if or $container.envFromExistingSecret $container.envFromExistingSecrets }}
envFrom:
  {{- with $container.envFromExistingSecret }}
  - secretRef:
      name: {{ . }}
  {{- end }}
  {{- range $container.envFromExistingSecrets }}
  - secretRef:
      name: {{ . }}
  {{- end }}
{{- end }}
image: {{ default $root.Values.global.imageRegistry $container.imageRegistry }}/{{ $root.Values.global.infrahubRepository }}:{{ include "infrahub-helm.infrahubImageTag" $root }}
imagePullPolicy: {{ default $root.Values.global.imagePullPolicy $container.imagePullPolicy }}
{{- end }}
