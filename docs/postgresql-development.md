# Local PostgreSQL/PostGIS

The project uses PostgreSQL 16 with PostGIS 3.4 as the target single database.
The application still uses MongoDB until the repository migration in `todos.md` is
complete.

Set `REPOSITORY_BACKEND=postgres` to run the application against PostgreSQL after
applying migrations. MongoDB remains the default until controlled cutover.

The PostgreSQL repository integration suite uses a disposable database:

```powershell
$env:RUN_POSTGRES_TESTS="1"
python -m pytest tests/test_postgres_repository.py -q
```

The suite creates and drops `early_warnings_repository_test`. Do not use that name
for retained data.

## MongoDB Migration and Reconciliation

Before cutover, run the idempotent migration and require an exact match:

```powershell
python scripts/migrate_mongo_to_postgres.py `
  --report reports/mongo-postgres-reconciliation.json
```

After PostgreSQL becomes operational, new PostgreSQL-only records are expected. To
prove every MongoDB source record remains present while allowing those additions:

```powershell
python scripts/migrate_mongo_to_postgres.py --dry-run `
  --allow-target-additions `
  --report reports/mongo-postgres-reconciliation.json
```

The command exits nonzero when any MongoDB ID/checksum is missing. Cache and alert
validity windows are preserved exactly. The migration never deletes source records.

## Start

```powershell
docker compose up -d postgis
docker compose ps postgis
```

The development connection is configured through `DATABASE_URL` in `.env`:

```text
postgresql://early_warnings:early_warnings_dev@127.0.0.1:5433/early_warnings
```

The committed credentials are development defaults only. Production must supply
unique secrets through its secret manager.

## Verify

```powershell
docker compose exec postgis psql -U early_warnings -d early_warnings -c `
  "SELECT PostGIS_Full_Version();"
docker compose exec postgis psql -U early_warnings -d early_warnings -c `
  "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename;"
```

## Stop

```powershell
docker compose stop postgis
```

Do not run `docker compose down -v` unless the local database may be permanently
deleted. The named volume `early_warnings_postgis` persists data between restarts.

## Schema

Schema changes live in `database/migrations`. Apply and inspect them with:

```powershell
.\scripts\migrate_postgres.ps1 -Command status
.\scripts\migrate_postgres.ps1 -Command up
```

Rollback the latest revision only against a database where destructive rollback is
intended:

```powershell
.\scripts\migrate_postgres.ps1 -Command down
```

Each migration contains explicit `-- migrate:up` and `-- migrate:down` sections.
The runner executes each revision transactionally and records it in
`schema_migrations`. Migration tests must use a disposable database, never the
development database containing retained data.

## Warning History

Warning versions retain a canonical JSON snapshot for exact replay and normalized
columns for operational queries. Source forecast runs and approvals are stored in
relational link tables. Every candidate and status transition appends a complete
audit snapshot.

Database triggers reject updates and deletes on warning versions, source links,
approvals, and audit events. Corrections, cancellations, and expiry must therefore
be represented by new lifecycle versions rather than changing history.

## Reversible Cutover

Use the guarded command rather than editing `.env` manually:

```powershell
.\scripts\set_repository_backend.ps1 -Backend postgres
.\scripts\set_repository_backend.ps1 -Backend mongodb
```

The command checks PostgreSQL readiness and migration status, changes only
`REPOSITORY_BACKEND`, restarts Waitress, and requires repository-specific health.
If startup or health validation fails, it restores the previous `.env` file.

## Backup and Restore

Create a custom-format database backup and SHA-256 manifest:

```powershell
.\scripts\backup_postgres.ps1
```

Restore into an isolated verification database before relying on the backup:

```powershell
.\scripts\restore_postgres.ps1 `
  -Backup backups\early-warnings-YYYYMMDD-HHMMSS.dump `
  -Database early_warnings_restore_test
```

The September 22 rehearsal restored 17 forecast runs, two hazard findings, two
warning events, and both schema migrations. Rollback to MongoDB and forward cutover
to PostgreSQL both passed repository health and dashboard HTTP 200 checks.
