The bundled `infrahub` chart installs the `infrahub-backup` subchart `1.8.0`. It runs the [infrahub-backup 2.8.0](https://github.com/opsmill/infrahub-backup/releases/tag/v2.8.0) image, which this version of the chart needs:

- The image accepts an external Neo4j 2026.10.1 database, the Neo4j version that the `infrahub` chart installs. The 2.6.1 image refuses it with `the database utility (2026.05.0) is older than the server (2026.10.1)`.
- The restore completes on a deployment that has no `message-queue` service. The `infrahub` chart no longer installs RabbitMQ, and on such a deployment the restore of the 2.6.1 image stopped with `failed to resolve workload for message-queue`.
- The restore deletes the keys of the Valkey cache when Valkey requires a password.
