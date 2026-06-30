# U.S. Government Interest Data Downloader

A small Python command-line application that downloads U.S. Treasury interest-rate data from the official Treasury FiscalData API.

The current dataset is `avg_interest_rates`: **Average Interest Rates on U.S. Treasury Securities**.

## Run locally

```bash
python3 -m build.app.main --output data/us_gov_interest_rates.csv
```

Optional date filtering:

```bash
python3 -m build.app.main \
  --start-date 2026-01-01 \
  --end-date 2026-06-30 \
  --output data/us_gov_interest_rates.csv
```

JSON output:

```bash
python3 -m build.app.main --format json --output data/us_gov_interest_rates.json
```


## Run with Docker Compose

```bash
docker compose up --build
```

The default Compose command writes `data/us_gov_interest_rates.csv`. To pass different options:

```bash
docker compose run --rm us-gov-interest-downloader \
  --format json \
  --output data/us_gov_interest_rates.json
```

## Run with Docker

```bash
docker build -f build/Dockerfile -t us-gov-interest-downloader .
docker run --rm -v "$PWD/data:/app/data" us-gov-interest-downloader \
  --output data/us_gov_interest_rates.csv
```

## TLS diagnostics

The app verifies TLS certificates by default. If your local Python trust store is intercepted by a trusted corporate proxy and downloads fail with a certificate-chain error, you can retry with `--insecure` for diagnostics:

```bash
python3 -m build.app.main --insecure --output data/us_gov_interest_rates.csv
```

Do not use `--insecure` on untrusted networks.

## Test

```bash
python3 -m unittest tests.test_interest_downloader
```

## Data source

- Treasury FiscalData API base: `https://api.fiscaldata.treasury.gov/services/api/fiscal_service`
- Dataset endpoint used by this app: `/v2/accounting/od/avg_interest_rates`
