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
