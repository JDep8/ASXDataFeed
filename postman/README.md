# Postman test suite

This collection tests the local API using synthetic data only. It covers all four history boundaries and an invalid symbol:

| Symbol | Synthetic history | Expected CAGR availability |
| --- | ---: | --- |
| `LONG.AU` | 11 years | 3, 5 and 10 years |
| `MID8.AU` | 8 years | 3 and 5 years |
| `MID4.AU` | 4 years | 3 years |
| `NEW.AU` | 60 days | None |
| `INVALID.AU` | Not seeded | HTTP 404 |

## Prepare the API

Keep `ASX_PROVIDER=simulated` in the local `.env`, set a private `ASX_API_TOKEN`, and run:

```powershell
.\.venv\Scripts\asx-data-feed.exe seed-demo
.\.venv\Scripts\asx-data-feed.exe serve
```

## Run in Postman

1. Import `ASXDataFeed.postman_collection.json`.
2. Import `ASXDataFeed.local.postman_environment.json`.
3. Select the **ASXDataFeed Local** environment.
4. Set its `apiToken` current value to the same value as `ASX_API_TOKEN` in `.env`.
5. Run the complete **ASXDataFeed V1** collection.

The environment file contains no credential. Do not export and commit an environment after adding a real token.
