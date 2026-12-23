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
