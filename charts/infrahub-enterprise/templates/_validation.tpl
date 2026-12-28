{{/* Helm checks for a nonblank string. Infrahub decides which values it accepts. */}}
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

{{- define "infrahub.validateNeo4jAgreement" -}}
{{- if .Values.infrahub.neo4j.enabled }}
  {{- /* The Neo4j chart appends env to the same ConfigMap after the license setting. */}}
  {{- $agreement := .Values.infrahub.neo4j.neo4j.acceptLicenseAgreement }}
  {{- $env := .Values.infrahub.neo4j.env | default dict }}
  {{- $key := "NEO4J_ACCEPT_LICENSE_AGREEMENT" }}
  {{- if and (hasKey $env $key) (not (deepEqual (get $env $key) $agreement)) }}
    {{- fail "infrahub.neo4j.neo4j.acceptLicenseAgreement and infrahub.neo4j.env.NEO4J_ACCEPT_LICENSE_AGREEMENT set different values. Remove NEO4J_ACCEPT_LICENSE_AGREEMENT from infrahub.neo4j.env." }}
  {{- end }}
{{- end }}
{{- end -}}
