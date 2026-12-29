## [infrahub-observability-0.4.0](https://github.com/opsmill/infrahub-helm/releases/tag/infrahub-observability-0.4.0) - 2026-12-29

### Removed

- Removed the RabbitMQ scrape job (`message-queue`, `<infrahub-release>-message-queue:9419`), the log stage that parsed the logs of the `message-queue` component and the RabbitMQ Instance Monitoring dashboard, because the `infrahub` chart no longer installs RabbitMQ from version 5.0.0. With an earlier `infrahub` chart, which installs RabbitMQ, the stack no longer collects the RabbitMQ metrics. The RabbitMQ logs still reach Loki, without the `level` and `timestamp` labels that the removed stage set.

### Added

- Add the Grafana MCP server, which lets an AI assistant such as Claude Code read the metrics, logs and traces of the stack through Grafana. It is the `grafana-mcp` chart of the Grafana community (version 0.37.0), installed as a dependency, and it is off by default (`grafana-mcp-infrahub.enabled`). It needs a token for the assistant (`grafana-mcp.serverAuth`), only reads, and sends no usage statistics. A hook Job creates a Grafana service account with the Viewer role and stores its token in a Secret. The chart refuses to render when a read-only option is removed, and when a `LoadBalancer` or `NodePort` Service does not serve HTTPS.

### Changed

- The chart now reads the task manager at the Service `infrahub-task-manager`, the name that the `infrahub` chart uses from version 5.0.0, instead of `prefect-server`. With an earlier `infrahub` chart, set `prefectExporter.prefectApiUrl` to `http://prefect-server:4200/api`. This URL now also gives the address that Alloy scrapes the metrics of the task manager from.

## [infrahub-observability-0.3.0](https://github.com/opsmill/infrahub-helm/releases/tag/infrahub-observability-0.3.0) - 2026-10-21

### Fixed

- Added `prefectExporter.readinessProbe` and `prefectExporter.extraEnv`, and raised the default readiness probe timeout to 10 seconds, so the prefect-exporter pod becomes Ready on instances where `/metrics` takes more than 1 second to respond.

## [infrahub-observability-0.2.0](https://github.com/opsmill/infrahub-helm/releases/tag/infrahub-observability-0.2.0) - 2026-07-07

### Added

- Added `prefectExporter.containerSecurityContext` so a container-level `securityContext` can be set on the prefect-exporter container, in addition to the existing pod-level `prefectExporter.securityContext`. This lets the deployment satisfy cluster policies that require a container-level security context. It is empty by default and therefore non-breaking.
