## [infrahub-backup-1.8.0](https://github.com/opsmill/infrahub-helm/releases/tag/infrahub-backup-1.8.0) - 2026-12-29

### Fixed

- Updated the `infrahub-backup` image to [2.8.0](https://github.com/opsmill/infrahub-backup/releases/tag/v2.8.0):

  - A backup and a restore now accept an external Neo4j 2026.10.1 database, the Neo4j version that the `infrahub` chart `5.0.0` installs. The 2.6.1 image carries older Neo4j tools and refuses this server with `the database utility (2026.05.0) is older than the server (2026.10.1)`.
  - A restore now completes on a deployment that has no `message-queue` service, such as an Infrahub deployment that uses the Redis driver of the message bus instead of RabbitMQ. With the 2.6.1 image, the restore stopped with `failed to resolve workload for message-queue` after it had stopped the Infrahub services.
  - A restore now deletes the keys of a Valkey cache that requires a password, when the official Valkey chart installs this cache. Earlier images logged `Failed to wipe cache data`.

## [infrahub-backup-1.7.1](https://github.com/opsmill/infrahub-helm/releases/tag/infrahub-backup-1.7.1) - 2026-11-26

### Fixed

- Updated the `infrahub-backup` image to [2.6.1](https://github.com/opsmill/infrahub-backup/releases/tag/v2.6.1), which has the Neo4j 2026.05.0 tools. The 2.6.0 image had the Neo4j 2025.10.1 tools and refused to back up the Neo4j 2026.05.0 server that the `infrahub` chart deploys.

## [infrahub-backup-1.7.0](https://github.com/opsmill/infrahub-helm/releases/tag/infrahub-backup-1.7.0) - 2026-11-16

### Added

- Added `externalDatabase` values for a Neo4j or PostgreSQL database that runs outside the Infrahub namespace: `allowRestore`, `insecureTLS`, `timeout`, `neo4jAddress`, `neo4jBackupPort` and `postgresAddress`. Each one sets the matching infrahub-backup environment variable. These values need infrahub-backup 2.6.0 or later.
- Added `restore.options.neo4jClusterOnlineTimeout`, which sets how long a restore waits for the database to come online on every server of a Neo4j cluster. It needs infrahub-backup 2.4.1 or later.

### Changed

- A restore Job or CronJob with `restore.storage.s3.key` now also sets `INFRAHUB_S3_BUCKET`, `INFRAHUB_S3_PREFIX` and `INFRAHUB_S3_ENDPOINT`. A restore of an external Neo4j database copies the archive into this bucket, under `seed/`, for the Neo4j servers to download, so its credentials need write access to the bucket. The archive download does not change.
- Bumped the `infrahub-backup` image to `2.6.0`, which the `externalDatabase` values need. It backs up and restores a Neo4j Enterprise or PostgreSQL database that runs outside the Infrahub namespace. The backup and restore pods of this chart run in the Infrahub namespace, so `infrahub-backup` runs the database tools in its own container, creates no Job and no Secret, and needs no change to the Role of the chart. See the [infrahub-backup 2.5.0](https://github.com/opsmill/infrahub-backup/releases/tag/v2.5.0) and [2.6.0](https://github.com/opsmill/infrahub-backup/releases/tag/v2.6.0) release notes.

## [infrahub-backup-1.6.0](https://github.com/opsmill/infrahub-helm/releases/tag/infrahub-backup-1.6.0) - 2026-11-06

### Added

- Added `cronJob.timeZone`, which sets the time zone of the backup and restore CronJob schedules, and `priorityClassName`, which sets the priority class of the backup and restore pods.

### Changed

- Bumped the `infrahub-backup` image to `2.4.1`. A restore into a Neo4j cluster now creates the database from the server that holds the restored data, and fails with the reason Neo4j gives when the database does not come online. A restore now empties Redis and RabbitMQ without deleting their files. See the [infrahub-backup 2.4.1 release notes](https://github.com/opsmill/infrahub-backup/releases/tag/v2.4.1).

## [infrahub-backup-1.5.0](https://github.com/opsmill/infrahub-helm/releases/tag/infrahub-backup-1.5.0) - 2026-11-03

### Added

- Added `extraEnv`, `extraVolumes` and `extraVolumeMounts` to the backup and restore Jobs and CronJobs, for example to trust a private CA for an S3 endpoint through `SSL_CERT_FILE` instead of turning TLS verification off.

### Fixed

- Fixed the backup CronJob leaving out `job.backoffLimit` when it was `0`, the default: Kubernetes then retried a failed scheduled backup up to 6 times, and in Community Edition every attempt stops and restarts the Infrahub services. The backup CronJob now sets the value like the other three Jobs.

## [infrahub-backup-1.4.0](https://github.com/opsmill/infrahub-helm/releases/tag/infrahub-backup-1.4.0) - 2026-10-26

### Changed

- Bumped the `infrahub-backup` image to `2.4.0`. See the [infrahub-backup 2.4.0 release notes](https://github.com/opsmill/infrahub-backup/releases/tag/v2.4.0).

## [infrahub-backup-1.3.0](https://github.com/opsmill/infrahub-helm/releases/tag/infrahub-backup-1.3.0) - 2026-08-05

### Added

- Added a scheduled restore mode: `restore.mode=cronjob` with `restore.schedule` renders a CronJob instead of a one-shot Job, and `restore.storage.s3.latest=true` (with the new `restore.storage.s3.prefix`) restores the newest backup under the bucket/prefix instead of naming an exact archive — enabling an unattended, recurring prod → staging sync. The bundled `infrahub-backup` image was bumped to `2.3.0`, which provides the required `restore --latest` support. Invalid combinations (both or neither of `key`/`latest`, cronjob mode with local storage, cronjob restore alongside `backup.enabled`) now fail at render time. ([#80](https://github.com/opsmill/infrahub-helm/issues/80))

## [infrahub-backup-1.2.1](https://github.com/opsmill/infrahub-helm/releases/tag/infrahub-backup-1.2.1) - 2026-06-26

### Fixed

- Bumped the `infrahub-backup` image to `1.7.4`, which fixes backup and restore Jobs failing against the task-manager PostgreSQL with `password authentication failed for user "postgres"`.
