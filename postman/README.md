# DailyBars Postman suites

## External HTTPS

Import [external collection](DailyBars.external.postman_collection.json) and [external environment](DailyBars.external.postman_environment.json). Select **DailyBars External**. The HTTPS base URL is prefilled. Fill cfAccessClientId and cfAccessClientSecret in the environment's local values. The collection sends only those two credentials. It includes **Symbol snapshot**, **Company financials**, and **Research and enrichment** examples, plus operational and bounded-history requests. A `200` can contain pending or unavailable research sections; inspect each section's status.

## Local live API

On HOMESERVER import the [local collection](DailyBars.local.postman_collection.json) and [local environment](DailyBars.local.postman_environment.json). Select **DailyBars Local** and set apiToken to ASX_API_TOKEN in the local environment. The collections include price, history, refresh-status and missing-symbol examples.

## Synthetic regression

The [original collection](ASXDataFeed.postman_collection.json) and [synthetic environment](ASXDataFeed.local.postman_environment.json) check listing ages and a missing ticker. Run seed-demo and serve with a separate simulated database/port. Point its environment at that simulated server.

[API and status guide](../docs/API.md)
