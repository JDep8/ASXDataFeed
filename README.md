# DailyBars ASX Data Feed

FastAPI and SQLite service for ASX market data, company and fund reference
information, dividends, financials, enrichment, and ingestion status.

## Production service

- API: <https://api.dailybars.com.au>
- Dashboard: <https://api.dailybars.com.au/dashboard>
- OpenAPI: <https://api.dailybars.com.au/docs>
- Production host: `VC-PROD-01` (`51.161.179.16`)
- Application path on the server: `/opt/vc/asxdatafeed`
- Access: Cloudflare Access Service Auth. External requests use the Client ID
  and Client Secret headers stored as local Postman variables.

## Technical references

- [API contract](docs/API.md)
- [Field dictionary](docs/API-FIELDS.md)
- [Client workflows](docs/API-USE-CASES.md)
- [Postman collection guide](postman/README.external.md)
- [Server operations and recovery](docs/OPERATIONS.md)
- [Deployment and maintenance](deployment/DEPLOYMENT.md)
- [Technical API and Postman ZIP](dist/DailyBars-Technical-API-Pack.zip)
- [Market data design](docs/AUSTRALIAN-MARKET-DESIGN.md)
- [Integration checklist](docs/DATA_SOURCES_CHECKLIST.md)

The service is read-only to API consumers. Ingestion and enrichment jobs write
to the server's SQLite database on the configured schedule.
