# MarketHub on MongoDB

## Starting MarketHub

Complete the [first-time setup](../README.md#quick-start-on-windows). A fresh installation initializes its own database. If you already migrated to MongoDB, use the same Windows account and `MARKET_HOME`. Only existing PostgreSQL installations need the import steps below.

## How storage works

- **Windows development** uses MongoDB Community Server 8. The launcher locates mongod.exe on PATH or under Program Files, then reuses or starts a dedicated, authenticated single-member replica set named marketHubLocal on 127.0.0.1 port 55438. This supports transactions. A single member provides no automatic failover.
- **Data location** is MARKET_HOME/mongodb. Keep the entire private directory outside the project and outside cloud sync. Windows DPAPI protects the credentials for the local account. Retain replica.key and credentials.dpapi. Never post the directory, connection string or log files. Use a consistent backup and test restoration before relying on it.
- **Remote or production** deployments require MARKET_MONGO_URI for a dedicated transaction-capable replica set. Use authentication, TLS for remote connections and a restricted application user with readWrite access to market_imports and market_demo. A standalone mongod cannot run the required transactions. Use MARKET_TEST_MONGO_URI on an isolated test deployment with access to market_tests for tests.
- **Modes** use separate databases called market_imports and market_demo. Each contains 20 application collections plus counters and storage_version. Numeric IDs remain in API responses. MongoDB also assigns an internal _id. The application checks references and unique indexes prevent duplicate accounts, listing identities and watches.
- **Example** — A buyer tracks product 42. The watches document holds the user ID, product ID and rule. Each store has its own listing. New price readings go into observations. The catalogue uses a MongoDB $lookup to find each listing’s latest price. A matching alert can create a notification and a job in the same transaction. The worker claims due jobs atomically before sending mail. Keep one server and one worker per installation.

## Upgrading another PostgreSQL installation

Stop all old MarketHub servers and workers first. Keep the original data and back up both modes. Use the same MARKET_HOME and Windows user as the original launcher or configure MARKET_DATABASE_URL for the existing PostgreSQL source. Choose an empty MongoDB destination. Run these commands in the project with the Python virtual environment active before launching the new app.

```powershell
python -m pip install -r requirements.txt
python -m pip install "psycopg[binary]==3.3.10"
python -m backend.migration
```

Only the importer needs Psycopg. Each mode is read in a read-only repeatable-read transaction. The importer preserves every application field and verifies values and duplicate counts inside a MongoDB transaction. It initializes ID counters, then records a version marker. A failed copy rolls back that mode. Re-running skips completed imports and refuses to merge existing records. An older SQLite-only installation must first go through the prior PostgreSQL migration.

After verifying the import, start the new app and check /api/health. PostgreSQL receives no further application updates. To roll back before any new writes, stop MarketHub and restore the previous source and environment with the original database. If there have been new writes, first preserve and reconcile them. Reopening the old database alone would lose those changes from view.
