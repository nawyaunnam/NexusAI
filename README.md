# NexusAI

A local business intelligence dashboard built with Python, SQLite, JavaScript and SVG. Server-Sent Events refresh the browser every two seconds. Each source shows its own observation date, retrieval time and connection status.

## Run locally

Use Python 3.11 or newer. From the repository root on macOS or Linux, run

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python server.py --mode live
```

Open http://127.0.0.1:8000 or use the live launch configuration in NexusAI.code-workspace after installing the dependencies.

## Data and configuration

Open-Meteo supplies New York weather, FRED supplies monthly US unemployment observations, and Open Food Facts supplies product metadata. The first run downloads the [UCI Online Retail workbook](https://doi.org/10.24432/C5BW33) and caches historical sales and customer segments locally. The original dataset covers December 2010 through December 2011 (D. Chen, 2015, CC BY 4.0). Segments use purchase frequency and recency.

Copy .env.example to .env.local for optional integrations. Set CENSUS_API_KEY for Census, SEC_USER_AGENT with an application name and contact email for Apple filing metadata, and GEMINI_API_KEY for a Gemini project with available quota. Restart after changes. Asking Gemini sends the question, public data summaries and aggregate transaction totals to Google.

## Retail operations

Run `.venv/bin/python server.py --mode demo` for simulated purchases in a separate database. Inventory is finite. The dashboard tracks low stock, unusual quantities, moving-average forecasts and approval history. Approvals record intent only.

Live mode starts with an empty catalog. Configure products in SQLite and set NEXUS_INGEST_TOKEN (at least 24 characters) before sending authenticated POST requests to /api/events with a unique id, sku and integer quantity. Historical data never contributes to live sales.

This local development server has no multi-user authentication. Keep it on loopback.

## Tests

Run `.venv/bin/python -m unittest discover -v` to exercise ingestion, streaming, approvals, source failures, historical aggregation and mocked Gemini responses.
