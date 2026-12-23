# Database of the task manager

The task manager uses a PostgreSQL database. It holds the task history, and what Infrahub needs to start its tasks: the Prefect deployments, and the Prefect automations, for example those that send your webhooks. By default the `infrahub` chart installs PostgreSQL 18 with the [PostgreSQL chart of CloudPirates](https://github.com/CloudPirates-io/helm-charts/tree/main/charts/postgres), under the `prefect-server.postgres` key, and the official `postgres` image.

The default values do not store the database on a persistent volume, so its content is lost each time the database pod is deleted. Set `prefect-server.postgres.persistence.enabled` to `true` to keep it. After a loss, restart the task manager, then [configure the task manager on an empty database](#configuring-the-task-manager-on-an-empty-database).

## Passwords of the database

The chart creates the user `prefect`, whose default password is `prefect-rocks`, and the superuser `postgres`, whose default password is `postgres`. Set your own passwords before you install the chart, because PostgreSQL reads them only when it starts on an empty data directory:

```yaml
prefect-server:
  postgres:
    customUser:
      password: change-me
    auth:
      password: change-me-too
```

To keep the password of the `prefect` user in a Kubernetes Secret, create a Secret with these keys:

- `CUSTOM_USER`, `CUSTOM_DB` and `CUSTOM_PASSWORD`: the name of the user, the name of its database and its password.
- `connection-string`: the connection URL with the same user, database and password, `postgresql+asyncpg://<user>:<password>@<release>-task-manager-db.<namespace>:5432/<database>`.

Then give its name to the database and to the task manager:

```yaml
prefect-server:
  postgres:
    customUser:
      existingSecret: task-manager-database
  secret:
    create: false
```

## Using a PostgreSQL server that the chart does not install

Set `prefect-server.postgres.enabled` to `false` and give the connection in `prefect-server.secret`:

```yaml
prefect-server:
  postgres:
    enabled: false
  secret:
    host: postgresql.example.com
    port: 5432
    database: prefect
    username: prefect
    password: change-me
```

To keep the connection in a Kubernetes Secret, store the connection URL (`postgresql+asyncpg://<user>:<password>@<host>:<port>/<database>`) in the key `connection-string` of a Secret, set `prefect-server.secret.create` to `false` and give the name of the Secret in `prefect-server.secret.name`.

## Configuring the task manager on an empty database

When the task manager starts on an empty database, it creates the tables, but not the Prefect deployments and automations of Infrahub. Until you create them, Infrahub runs no task and sends no webhook. Run these two commands in a pod of the API server:

```sh
kubectl -n <namespace> exec deployment/<fullname>-infrahub-server -- infrahub tasks init
kubectl -n <namespace> exec deployment/<fullname>-infrahub-server -- infrahub upgrade --no-task-history-cleanup
```

- `infrahub tasks init` creates the work pool, the work queues with their priorities, and the Prefect deployments.
- `infrahub upgrade` creates all the automations. It also runs the Infrahub database migrations that have not run yet.

`<fullname>` is the release name when it contains `infrahub`, and `<release>-infrahub` otherwise. You can run both commands again on a database that is not empty.

## Upgrading from a chart version before 6.0.0

From version 6.0.0, the database of the task manager is PostgreSQL 18, which the chart installs with the PostgreSQL chart of CloudPirates under `prefect-server.postgres`. Before, it was PostgreSQL 14, which the chart installed with the PostgreSQL chart of Bitnami under `prefect-server.postgresql`.

`helm upgrade` does not copy the content of the database: PostgreSQL 18 starts empty. What you do depends on your values:

- You use a PostgreSQL server that the chart does not install: move `prefect-server.postgresql.enabled: false` to `prefect-server.postgres.enabled: false`. Your database does not change.
- The database has no persistent volume, which is the default: move your values to their [new keys](#new-key-for-each-prefect-serverpostgresql-key), upgrade the release, then [configure the task manager on an empty database](#configuring-the-task-manager-on-an-empty-database). The task history from before the upgrade is lost, as it is each time the database pod is deleted.
- The database has a persistent volume (`prefect-server.postgresql.primary.persistence.enabled: true`): move your values to their new keys, then follow [Moving a persistent task manager database to PostgreSQL 18](#moving-a-persistent-task-manager-database-to-postgresql-18) to keep the task history.

The upgrade stops with a message, and changes nothing in the cluster, while your values hold the `prefect-server.postgresql` key.

If you upgrade from a version before 5.0.0, also follow [Upgrading from a chart version before 5.0.0](../charts/infrahub/README.md#upgrading-from-a-chart-version-before-500).

### New key for each `prefect-server.postgresql` key

The new keys are those of the [PostgreSQL chart of CloudPirates](https://github.com/CloudPirates-io/helm-charts/tree/main/charts/postgres).

| Key under `prefect-server.postgresql` | New key under `prefect-server.postgres` |
|---------------------------------------|-----------------------------------------|
| `enabled` | `enabled` |
| `auth.username`, `auth.password`, `auth.database` | `customUser.name`, `customUser.password`, `customUser.database` |
| `auth.existingSecret` | `customUser.existingSecret`, with `prefect-server.secret.create: false`. The Secret needs [other keys](#passwords-of-the-database) |
| `image` | `image`. The image is now the official `postgres` image |
| `primary.persistence.enabled`, `.size`, `.storageClass` | `persistence.enabled`, `.size`, `.storageClass` |
| `primary.resources` | `resources` |
| `primary.podLabels` | `podLabels` |
| `primary.extraEnvVars` with `POSTGRESQL_MAX_CONNECTIONS` | `config.postgresql.max_connections` |
| `primary.podSecurityContext`, `primary.containerSecurityContext` | `podSecurityContext`, `containerSecurityContext`, without the `enabled` key |

### Kubernetes resources of the database that get another name

| Resource | Name before 6.0.0 | Name from 6.0.0 |
|----------|-------------------|-----------------|
| StatefulSet, Service and Secret of PostgreSQL | `<release>-postgresql` | `<release>-task-manager-db` |
| Volume claim of PostgreSQL | `data-<release>-postgresql-0` | `data-<release>-task-manager-db-0` |

The database pod keeps its label `infrahub/service: task-manager-db`, which infrahub-backup uses to find it.

### Why the upgrade does not move the data

- PostgreSQL 18 does not open a data directory of PostgreSQL 14.
- `helm upgrade` creates the PostgreSQL 18 StatefulSet and deletes the PostgreSQL 14 StatefulSet in the same operation. A Helm hook cannot copy the data, because a `pre-upgrade` hook runs before PostgreSQL 18 exists, and a `post-upgrade` hook runs after PostgreSQL 14 is deleted.

### Moving a persistent task manager database to PostgreSQL 18

These steps dump the database before the upgrade and restore the dump after it. Infrahub is not available from step 1 to step 6. Replace `<namespace>`, `<release>` and `<chart>`, and replace `<fullname>` with the release name when it contains `infrahub`, and with `<release>-infrahub` otherwise. The commands use the default user `prefect` and the default database `server`.

1. Stop the API server and the task workers, so that no task runs during the upgrade. Keep the task manager running: when `upgrade.enabled` is `true`, the upgrade job of the chart connects to it.

   ```sh
   kubectl -n <namespace> scale deployment <fullname>-infrahub-server <fullname>-infrahub-task-worker --replicas=0
   ```

2. Dump the database to a file on your computer. What the task manager writes after this command is not in the dump.

   ```sh
   OLD_PASSWORD="$(kubectl -n <namespace> get secret <release>-postgresql -o jsonpath='{.data.password}' | base64 -d)"
   kubectl -n <namespace> exec <release>-postgresql-0 -- \
     env PGPASSWORD="$OLD_PASSWORD" pg_dump -Fc -h localhost -U prefect -d server > task-manager.dump
   ```

3. Upgrade the release with your new values, with `prefect-server.postgres.persistence.enabled` set to `true`. Then wait for PostgreSQL 18.

   ```sh
   helm upgrade <release> <chart> -n <namespace> -f values.yaml
   kubectl -n <namespace> rollout status statefulset/<release>-task-manager-db
   ```

4. Stop the API server and the task workers again, which `helm upgrade` can start, and stop the task manager. PostgreSQL cannot replace a database that a client is connected to. If the background services of the task manager have their own Deployment, add `infrahub-task-manager-background-services` to the first command.

   ```sh
   kubectl -n <namespace> scale deployment <fullname>-infrahub-server <fullname>-infrahub-task-worker infrahub-task-manager --replicas=0
   kubectl -n <namespace> wait --for=delete pod -l app.kubernetes.io/name=prefect-server --timeout=120s
   ```

5. Restore the dump. The command replaces the `server` database with the one of the dump, and stops at the first error.

   ```sh
   kubectl -n <namespace> exec -i <release>-task-manager-db-0 -- \
     pg_restore -U postgres -d postgres --clean --if-exists --create --exit-on-error < task-manager.dump
   ```

6. Start the Deployments again, with the numbers of replicas of your values. Start the task manager first, and `infrahub-task-manager-background-services` with it if you stopped it.

   ```sh
   kubectl -n <namespace> scale deployment infrahub-task-manager --replicas=1
   kubectl -n <namespace> rollout status deployment/infrahub-task-manager
   kubectl -n <namespace> scale deployment <fullname>-infrahub-server <fullname>-infrahub-task-worker --replicas=<replicas>
   kubectl -n <namespace> rollout status deployment/<fullname>-infrahub-server
   ```

7. Update the Prefect deployments and automations. Those of the dump are from before the upgrade.

   ```sh
   kubectl -n <namespace> exec deployment/<fullname>-infrahub-server -- infrahub tasks init
   kubectl -n <namespace> exec deployment/<fullname>-infrahub-server -- infrahub upgrade --no-task-history-cleanup
   ```

8. Check that Infrahub shows the tasks from before the upgrade. Then delete the volume claim of PostgreSQL 14, which the upgrade keeps.

   ```sh
   kubectl -n <namespace> delete pvc data-<release>-postgresql-0
   ```
