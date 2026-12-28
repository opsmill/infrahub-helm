Updated the `infrahub-backup` image to [2.8.0](https://github.com/opsmill/infrahub-backup/releases/tag/v2.8.0):

- A backup and a restore now accept an external Neo4j 2026.10.1 database, the Neo4j version that the `infrahub` chart `5.0.0` installs. The 2.6.1 image carries older Neo4j tools and refuses this server with `the database utility (2026.05.0) is older than the server (2026.10.1)`.
- A restore now completes on a deployment that has no `message-queue` service, such as an Infrahub deployment that uses the Redis driver of the message bus instead of RabbitMQ. With the 2.6.1 image, the restore stopped with `failed to resolve workload for message-queue` after it had stopped the Infrahub services.
- A restore now deletes the keys of a Valkey cache that requires a password, when the official Valkey chart installs this cache. Earlier images logged `Failed to wipe cache data`.
