{{/*
Expand the name of the chart.
*/}}
{{- define "infrahub-helm.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
We truncate at 63 chars because some Kubernetes name fields are limited to this (by the DNS naming spec).
If release name contains chart name it will be used as a full name.
*/}}
{{- define "infrahub-helm.fullname" -}}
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
Create chart name and version as used by the chart label.
*/}}
{{- define "infrahub-helm.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Common labels
*/}}
{{- define "infrahub-helm.labels" -}}
helm.sh/chart: {{ include "infrahub-helm.chart" . }}
{{ include "infrahub-helm.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- if gt (len .Values.global.commonLabels) 0 }}
{{ .Values.global.commonLabels | toYaml }}
{{- end }}
{{- end }}

{{/*
Common annotations
*/}}
{{- define "infrahub-helm.annotations" -}}
{{- if gt (len .Values.global.commonAnnotations) 0 -}}
{{ .Values.global.commonAnnotations | toYaml }}
{{- end }}
{{- end }}

{{/*
Selector labels
*/}}
{{- define "infrahub-helm.selectorLabels" -}}
app.kubernetes.io/name: {{ include "infrahub-helm.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- if gt (len .Values.global.podLabels) 0 }}
{{ .Values.global.podLabels | toYaml }}
{{- end }}
{{- end }}

{{/*
Tag of the Infrahub image.
Defaults to the chart appVersion, unless overridden with global.infrahubTag.
When global.infrahubImageFlavor is set (e.g. "avd"), it is appended to the
resolved tag as "-<flavor>" so a flavored image can be selected while the
version still tracks the chart appVersion.
*/}}
{{- define "infrahub-helm.infrahubImageTag" -}}
{{- $tag := .Values.global.infrahubTag | default .Chart.AppVersion -}}
{{- with .Values.global.infrahubImageFlavor -}}
{{- $tag = printf "%s-%s" $tag . -}}
{{- end -}}
{{- $tag -}}
{{- end }}

{{/*
Arguments of the `infrahub upgrade` hook Job, as a YAML list.
The Job skips the task history cleanup, because Helm waits at most 5 minutes
for a hook by default and the cleanup can take longer. `infrahub upgrade` has
the option from Infrahub 1.13 on, so the list leaves it out when
`global.infrahubTag` or the chart appVersion is an earlier version. A tag that
is not a version number, such as a branch name, gets the option.
*/}}
{{- define "infrahub-helm.upgradeArgs" -}}
{{- $tag := .Values.global.infrahubTag | default .Chart.AppVersion | toString -}}
{{- $hasOption := true -}}
{{- if regexMatch "^v?[0-9]+\\.[0-9]+(\\.[0-9]+)?(-[0-9A-Za-z.-]+)?$" $tag -}}
{{- if semverCompare "<1.13.0-0" $tag -}}
{{- $hasOption = false -}}
{{- end -}}
{{- end -}}
{{- $args := list -}}
{{- if $hasOption -}}
{{- $args = append $args "--no-task-history-cleanup" -}}
{{- end -}}
{{- concat $args (.Values.upgrade.extraArgs | default list) | toYaml -}}
{{- end }}

{{/*
Stops the installation with a message when the values hold a combination that cannot work.
*/}}
{{- define "infrahub-helm.validateValues" -}}
{{- $prefectServer := index .Values "prefect-server" -}}
{{- if $prefectServer.enabled -}}
{{- $backgroundServices := $prefectServer.backgroundServices -}}
{{- if and $backgroundServices.runAsSeparateDeployment (not $backgroundServices.command) -}}
{{- fail "prefect-server.backgroundServices.runAsSeparateDeployment is true, but prefect-server.backgroundServices.command is empty, and the Infrahub image has no default command for the background services. Use the infrahub-enterprise chart, which sets the command, or set prefect-server.backgroundServices.runAsSeparateDeployment to false, so that the task manager API server runs the background services." -}}
{{- end -}}
{{- with include "infrahub-helm.taskManager.differentSettings" . -}}
{{- fail (printf "The API server and the task manager must have the same value for %s. Set these variables in global.env, which both of them read, and not in the env of the API server. Also set INFRAHUB_CACHE_ADDRESS and INFRAHUB_CACHE_PORT in global.env when you turn Valkey off or change the name or the port of its Service." .) -}}
{{- end -}}
{{- end -}}
{{- end }}

{{/*
Names of the settings that the API server and the task manager need to share and that have two
different values, separated by commas. The prefect-server chart cannot read the values of this
chart outside `global`, so it cannot find these differences itself. The cache server counts only
with separate background services, because the task manager does not connect to it without them.
Left out: a setting that a Secret or a ConfigMap can hold, and a setting that the values give
directly to the task manager.
*/}}
{{- define "infrahub-helm.taskManager.differentSettings" -}}
{{- $prefectServer := index .Subcharts "prefect-server" -}}
{{- $server := $prefectServer.Values.server -}}
{{- $backgroundServices := $prefectServer.Values.backgroundServices -}}
{{- $infrahubServer := .Values.infrahubServer.infrahubServer -}}
{{- $taskManagerSettings := include "infrahub.taskManager.settings" $prefectServer | fromYaml -}}
{{- $serverEnv := mergeOverwrite (dict) (deepCopy (.Values.global.env | default dict)) (deepCopy ($infrahubServer.env | default dict)) -}}
{{- $serverSettings := dict -}}
{{- range concat (include "infrahub-helm.infrahub.defaultEnv" (dict "root" . "env" $serverEnv) | fromYamlArray) (include "infrahub-helm.infrahub.env" $serverEnv | fromYamlArray) -}}
{{- $_ := set $serverSettings .name (.value | default "") -}}
{{- end -}}
{{- $shared := "^INFRAHUB_(SIZE|TASK_MANAGER_.+)$" -}}
{{- if $backgroundServices.runAsSeparateDeployment -}}
{{- $cache := ternary "URL" "ADDRESS|PORT|USERNAME|PASSWORD|TLS_.+" (not (empty $serverSettings.INFRAHUB_CACHE_URL)) -}}
{{- $shared = printf "^INFRAHUB_(SIZE|TASK_MANAGER_.+|CACHE_(URL|%s))$" $cache -}}
{{- end -}}
{{- $sources := or .Values.global.envFromExistingSecrets $infrahubServer.envFromExistingSecret $infrahubServer.envFromExistingSecrets $server.extraEnvVarsCM $server.extraEnvVarsSecret $backgroundServices.extraEnvVarsCM $backgroundServices.extraEnvVarsSecret -}}
{{- $direct := list -}}
{{- range concat ($prefectServer.Values.global.prefect.env | default list) ($server.env | default list) ($backgroundServices.env | default list) -}}
{{- $direct = append $direct .name -}}
{{- end -}}
{{- $different := list -}}
{{- range $name := concat (keys $serverSettings) (keys $taskManagerSettings) | uniq | sortAlpha -}}
{{- $serverValue := get $serverSettings $name -}}
{{- $taskManagerValue := get $taskManagerSettings $name -}}
{{- $isInSource := and $sources (or (not $serverValue) (not $taskManagerValue)) -}}
{{- if and (regexMatch $shared $name) (ne $serverValue $taskManagerValue) (not $isInSource) (not (has $name $direct)) -}}
{{- $different = append $different $name -}}
{{- end -}}
{{- end -}}
{{- join ", " $different -}}
{{- end }}

{{/*
Create the name of the service account to use.
Returns an empty string when no ServiceAccount is created nor named, so that
the serviceAccountName field can be omitted from pod specs.
*/}}
{{- define "infrahub-helm.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "infrahub-helm.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{/*
Name for the HTTPRoute resource
*/}}
{{- define "infrahub-helm.httproute.name" -}}
{{- if .Values.infrahubServer.gatewayApi.httpRoute.name -}}
  {{- .Values.infrahubServer.gatewayApi.httpRoute.name -}}
{{- else -}}
  {{- printf "%s-httproute" (include "infrahub-helm.fullname" .) -}}
{{- end -}}
{{- end -}}

{{/*
Name for the Gateway resource
*/}}
{{- define "infrahub-helm.gateway.name" -}}
{{- if .Values.infrahubServer.gatewayApi.gateway.name -}}
  {{- .Values.infrahubServer.gatewayApi.gateway.name -}}
{{- else -}}
  {{- printf "%s-gateway" (include "infrahub-helm.fullname" .) -}}
{{- end -}}
{{- end -}}
