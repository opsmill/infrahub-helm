{{- define "infrahub.validateConfigPreset" -}}
{{- if and .Values.configPreset (index .Values "infrahub" "prefect-server" "enabled") }}
  {{- $redis := index .Values "infrahub" "prefect-server" "backgroundServices" "messaging" "redis" }}
  {{- $redisHost := default "" $redis.host }}
  {{- /* prefect-server ignores the host when a Redis URL is set, so the example value is harmless then. */}}
  {{- $hasRedisUrl := or $redis.url (and $redis.existingSecret $redis.existingSecretUrlKey) }}
  {{- $docketUrl := default "" (index .Values "infrahub" "prefect-server" "backgroundServices" "messaging" "docket" "url") }}

  {{- $errors := list }}

  {{- if and (not $hasRedisUrl) (eq (trim $redisHost) "example-infrahub-cache-master") }}
    {{- $errors = append $errors "infrahub.prefect-server.backgroundServices.messaging.redis.host still has the example value 'example-infrahub-cache-master', please set the correct hostname" }}
  {{- end }}

  {{- if contains "example-infrahub-cache-master" $docketUrl }}
    {{- $errors = append $errors "infrahub.prefect-server.backgroundServices.messaging.docket.url still has the example hostname 'example-infrahub-cache-master', please set the correct hostname (format: 'redis://<host>:<port>/<db>', e.g. 'redis://infrahub-cache-master:6379/2')" }}
  {{- end }}

  {{- if gt (len $errors) 0 }}
    {{- fail (printf "Validation errors:\n- %s" (join "\n- " $errors)) }}
  {{- end }}
{{- end -}}
{{- end -}}
{{/*
Stops the render unless the team accepts the Infrahub license agreement with
infrahub.licenseAgreement. Infrahub Enterprise also refuses to start without it,
but a failed render stops `helm upgrade` before any pod is replaced, so the
running version stays up.

The check reads only the chart value. A template cannot read a Secret, so a
license agreement passed through envFromExistingSecrets does not satisfy it.
Kubernetes gives `env` precedence over `envFrom`, so the chart value is the one
the pods receive.
*/}}
{{- define "infrahub.validateLicenseAgreement" -}}
{{- $value := .Values.infrahub.licenseAgreement }}
{{- $accepted := list "eval" "yes" }}
{{- if not (and (kindIs "string" $value) (has $value $accepted)) }}
  {{- $problem := "has a value that is not accepted" }}
  {{- if and (kindIs "bool" $value) $value }}
    {{- $problem = "is a boolean: YAML reads an unquoted yes as true, so quote it as \"yes\"" }}
  {{- else if or (kindIs "invalid" $value) (eq (toString $value) "") }}
    {{- $problem = "is empty" }}
  {{- end }}
  {{- fail (printf "infrahub.licenseAgreement %s. To accept the Infrahub license agreement at https://opsmill.com/legal, set infrahub.licenseAgreement to \"eval\" to evaluate Infrahub Enterprise. An organization with a contract with OpsMill sets the value that OpsMill gave it." $problem) }}
{{- end }}
{{- end -}}
