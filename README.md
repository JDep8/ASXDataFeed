# DailyBars ASX Data Feed

FastAPI and SQLite service for ASX prices, reference prices, dividends, and ingestion status.

| Resource | Location |
| --- | --- |
| API base URL | https://api.dailybars.com.au |
| Operations dashboard on HOMESERVER | http://127.0.0.1:8000/dashboard |
| Local Swagger UI | http://127.0.0.1:8000/docs |
| Integration | [API contract](docs/API.md) and [client workflows](docs/API-USE-CASES.md) |
| Download pack | [Technical API and Postman ZIP](dist/DailyBars-Technical-API-Pack.zip) |
| Setup, monitoring and recovery | [Windows runbook](docs/OPERATIONS.md) |
| Market data implementation | [Australian market design](docs/AUSTRALIAN-MARKET-DESIGN.md) |
| Example requests | [Postman suites](postman/README.md) |
| Data sources and completion checklist | [Source checklist](docs/DATA_SOURCES_CHECKLIST.md) |

The external API uses Cloudflare Access service authentication. Remote dashboard access can be enabled with a dedicated Cloudflare Access browser policy.
