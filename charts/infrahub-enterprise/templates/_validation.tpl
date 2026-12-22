{{- define "infrahub.validateConfigPreset" -}}
{{- if and .Values.configPreset (index .Values "infrahub" "prefect-server" "enabled") }}
  {{- $redis := index .Values "infrahub" "prefect-server" "backgroundServices" "messaging" "redis" }}
  {{- $redisHost := default "" $redis.host }}
  {{- /* prefect-server ignores the host when a Redis URL is set, so the example value is harmless then. */}}
  {{- $hasRedisUrl := or $redis.url (and $redis.existingSecret $redis.existingSecretUrlKey) }}
  {{- $docketUrl := default "" (index .Values "infrahub" "prefect-server" "backgroundServices" "messaging" "docket" "url") }}

  {{- $errors := list }}

  {{- /* hasPrefix also catches example-infrahub-cache-master, the example of the presets before Valkey. */}}
  {{- if and (not $hasRedisUrl) (hasPrefix "example-infrahub-cache" (trim $redisHost)) }}
    {{- $errors = append $errors (printf "infrahub.prefect-server.backgroundServices.messaging.redis.host still has the example value '%s', please set the correct hostname" (trim $redisHost)) }}
  {{- end }}

  {{- if contains "example-infrahub-cache" $docketUrl }}
    {{- $errors = append $errors "infrahub.prefect-server.backgroundServices.messaging.docket.url still has the example hostname 'example-infrahub-cache', please set the correct hostname (format: 'redis://<host>:<port>/<db>', e.g. 'redis://infrahub-cache:6379/2')" }}
  {{- end }}

  {{- if gt (len $errors) 0 }}
    {{- fail (printf "Validation errors:\n- %s" (join "\n- " $errors)) }}
  {{- end }}
{{- end -}}
{{- end -}}
{{/*
Stops the render while infrahub.licenseAgreement is empty or is not a string.
A failed render stops `helm upgrade` before any pod is replaced, so the running
version stays up.

The check does not list the values that Infrahub accepts. Infrahub checks the
value when the API servers and task workers start, and they do not start with a
value it does not accept. So a value that a later Infrahub version accepts, such
as a license key, needs no change to the chart.

The check reads only the chart value. A template cannot read a Secret, so a
license agreement passed through envFromExistingSecrets does not satisfy it.
Kubernetes gives `env` precedence over `envFrom`, so the chart value is the one
the pods receive.
*/}}
{{- define "infrahub.validateLicenseAgreement" -}}
{{- $value := .Values.infrahub.licenseAgreement }}
{{- $problem := "" }}
{{- if kindIs "bool" $value }}
  {{- $problem = "is a boolean, because YAML reads some unquoted words as true or false. Quote the value" }}
{{- else if kindIs "invalid" $value }}
  {{- $problem = "is empty" }}
{{- else if not (kindIs "string" $value) }}
  {{- $problem = "is not a string. Quote the value" }}
{{- else if eq (trim $value) "" }}
  {{- $problem = "is empty" }}
{{- end }}
{{- if $problem }}
  {{- fail (printf "infrahub.licenseAgreement %s. To accept the Infrahub license agreement at https://opsmill.com/legal, set infrahub.licenseAgreement to \"eval\" to evaluate Infrahub Enterprise. An organization with a contract with OpsMill sets the value that OpsMill gave it." $problem) }}
{{- end }}
{{- end -}}

{{/*
Helm --reuse-values can restore "yes" from the pre-1.13 chart. Only the new
Enterprise value records a choice independent of that former default.
The Neo4j chart validates its own accepted values.
*/}}
{{- define "infrahub.validateNeo4jAgreement" -}}
{{- if .Values.infrahub.neo4j.enabled }}
  {{- $agreement := .Values.neo4jLicenseAgreement }}
  {{- $database := .Values.infrahub.neo4j.neo4j.acceptLicenseAgreement }}
  {{- if or (not (kindIs "string" $agreement)) (empty $agreement) (not (deepEqual $agreement $database)) }}
    {{- fail "For bundled Neo4j, review https://neo4j.com/terms/licensing/ and set neo4jLicenseAgreement and infrahub.neo4j.neo4j.acceptLicenseAgreement to the same quoted value. Use \"eval\" to evaluate or \"yes\" if your organization has a Neo4j Enterprise license. An earlier chart may have supplied the database value by default." }}
  {{- end }}
  {{- /* The Neo4j chart appends env to the same ConfigMap after the confirmed value. */}}
  {{- $env := .Values.infrahub.neo4j.env | default dict }}
  {{- $key := "NEO4J_ACCEPT_LICENSE_AGREEMENT" }}
  {{- if and (hasKey $env $key) (not (deepEqual (get $env $key) $agreement)) }}
    {{- fail "neo4jLicenseAgreement and infrahub.neo4j.env.NEO4J_ACCEPT_LICENSE_AGREEMENT set different values. Remove NEO4J_ACCEPT_LICENSE_AGREEMENT from infrahub.neo4j.env." }}
  {{- end }}
{{- end }}
{{- end -}}
