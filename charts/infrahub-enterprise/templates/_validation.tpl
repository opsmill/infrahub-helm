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