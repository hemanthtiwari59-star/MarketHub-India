# MarketHub India

Compare matching product variants on Amazon India and Flipkart, follow their price history in INR, and get alerts when a price drops or an item returns to stock.

MarketHub uses React with JavaScript (JSX) for the interface, FastAPI for the API and background worker, and MongoDB for products, observations, user sessions and jobs. Redis can cache searches. Email delivery and local monitoring are optional.

## Quick start on Windows

Install Python 3.13, Node.js 22.12 or later with npm, and MongoDB Community Server 8. Alternatively, configure a transaction-capable MongoDB replica set with `MARKET_MONGO_URI`. See [database setup](docs/mongodb.md).

From the repository root, run the following in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd ci
npm.cmd run build
.\Start-MarketHub.cmd
```

Choose **4** for the demo. Open [MarketHub](http://127.0.0.1:8000) when the server starts and register a buyer account. Demo prices are synthetic. No provider key or email account is required.

For subsequent starts, double-click **Start-MarketHub.cmd**. Keep the terminal open while using the site. Press Ctrl+C before changing modes. Run `npm.cmd run build` again after editing the frontend.

## Choose a data source

| Mode | How to start | What you see |
| --- | --- | --- |
| Demo | Launcher **4** | A sample catalogue with 30 days of illustrative observations. Try the [price alert walkthrough](docs/setup.md#demo-mode). |
| File imports | Set `MARKET_MODE=imports` and run `python -m backend` in the project environment | An independent database populated from [authorized CSV or JSON snapshots](docs/providers.md). |
| Search1API | Launcher **1** | Search results and scheduled price checks after an administrator [enables discovery](docs/search1api.md). Searches and checks can consume provider credits. |

Live modes share the imports database. Demo accounts and saved items stay separate. A chart shows recorded observations, so short-lived changes between checks may be missed.

## Repository layout

| Path | Contents |
| --- | --- |
| `backend/` | API routes, authentication, matching, database access, worker and optional migration tools |
| `frontend/pages/` | Account, shopping, reporting and administration screens |
| `frontend/components/` | Shared controls, charts, product images and search settings |
| `frontend/main.jsx`, `frontend/logic.js` | Navigation, application state and display helpers |
| `public/`, `fixtures/` | Static assets and demo imports |
| `monitoring/`, `deploy/` | Monitoring configuration and a sample Linux service |
| `tests/`, `tools/` | Automated checks, linting and a local benchmark |

## Documentation

- [Launcher, Redis, email alerts and deployment](docs/setup.md)
- [Architecture and operating limits](docs/architecture.md) and [technology choices](docs/decisions.md)
- [API reference](docs/api.md) and [MongoDB storage and migration](docs/mongodb.md)
- [Monitoring and troubleshooting](docs/monitoring.md)
- [Development checks and historical results](docs/testing.md)

Keep credentials, database files and mail previews outside version control. The [environment template](.env.example) shows the available settings. See the [licence](LICENSE.md) and [third-party notices](THIRD_PARTY_NOTICES.txt).
