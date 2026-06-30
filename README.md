# U.S. Government Interest Data Downloader

A Python command-line application that downloads U.S. Treasury interest-rate data from the official Treasury FiscalData API.

The app has two runtime modes:

1. **Local mode** — when `AZ_APP_CONFIG` is not set, data is written to a local file.
2. **Azure mode** — when `AZ_APP_CONFIG` is set, the app uses Azure AD managed identity to read storage settings from Azure App Configuration and uploads the downloaded data to Azure Blob Storage.

The current dataset is `avg_interest_rates`: **Average Interest Rates on U.S. Treasury Securities**.

## Data flow

```text
Treasury FiscalData API
        |
        v
build.app.main
        |
        +-- local mode: writes data/us_gov_interest_rates.csv
        |
        +-- Azure mode: ManagedIdentityCredential
                 |
                 +-- reads Azure App Configuration
                 |       AZ_APP_CONFIG=<store>.azconfig.io
                 |
                 +-- uploads to Azure Blob Storage
```

## Azure managed identity mode

Set `AZ_APP_CONFIG` to your Azure App Configuration endpoint host or URL:

```bash
export AZ_APP_CONFIG=your-store.azconfig.io
python3 -m build.app.main
```

`AZ_APP_CONFIG` accepts either form:

```text
your-store.azconfig.io
https://your-store.azconfig.io
```

When `AZ_APP_CONFIG` is present, the app uses `ManagedIdentityCredential` for both Azure App Configuration and Blob Storage. It reads these App Configuration keys:

| Key | Required | Default | Purpose |
| --- | --- | --- | --- |
| `storage_account_name` | yes | none | Target Azure Storage account name, without `.blob.core.windows.net`. |
| `storage_container_name` | no | `interest-data` | Target Blob container. |
| `storage_blob_name` | no | `us_gov_interest_rates.csv` | Target Blob name/path. |

Example App Configuration values:

```text
storage_account_name=intereststorageprd
storage_container_name=treasury-data
storage_blob_name=rates/us_gov_interest_rates.csv
```

The managed identity needs at least:

- **App Configuration Data Reader** on the Azure App Configuration store.
- **Storage Blob Data Contributor** on the target storage account or container.

For AKS Workload Identity, the rendered Kubernetes manifests must include:

```yaml
apiVersion: v1
kind: ServiceAccount
metadata:
  annotations:
    azure.workload.identity/client-id: "<managed-identity-client-id>"
---
apiVersion: apps/v1
kind: Deployment
spec:
  template:
    metadata:
      labels:
        azure.workload.identity/use: "true"
    spec:
      serviceAccountName: us-gov-interest-downloader
```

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

The Compose file is stored under `build/`, so run it with `-f` from the repository root:

```bash
docker compose -f build/docker-compose.yml up --build
```

The default Compose command writes `data/us_gov_interest_rates.csv`. To pass different options:

```bash
docker compose -f build/docker-compose.yml run --rm us-gov-interest-downloader \
  --format json \
  --output data/us_gov_interest_rates.json
```

## Run with Docker

```bash
docker build -f build/Dockerfile -t us-gov-interest-downloader .
docker run --rm -v "$PWD/data:/app/data" us-gov-interest-downloader \
  --output data/us_gov_interest_rates.csv
```

Azure mode with Docker requires Azure identity environment/metadata to be available to the container. In AKS, prefer the Kubernetes deployment with Workload Identity instead of passing credentials manually.

## Kubernetes / Argo CD validation

Render the base manifest:

```bash
kubectl kustomize deploy/manifest/base
```

Render an environment overlay:

```bash
kubectl kustomize deploy/gitops/dev
```

Each environment overlay includes the base manifest and patches `AZ_APP_CONFIG` for that environment.

## TLS diagnostics

The app verifies TLS certificates by default. If your local Python trust store is intercepted by a trusted corporate proxy and downloads fail with a certificate-chain error, you can retry with `--insecure` for diagnostics:

```bash
python3 -m build.app.main --insecure --output data/us_gov_interest_rates.csv
```

Do not use `--insecure` on untrusted networks or as a normal production setting.

## Test

Run the test module from the repository root:

```bash
python3 -m unittest build.tests.test_interest_downloader
```

Optional validation commands:

```bash
python3 -m build.app.main --help
docker compose -f build/docker-compose.yml config
kubectl kustomize deploy/manifest/base
kubectl kustomize deploy/gitops/dev
```

## Data source

- Treasury FiscalData API base: `https://api.fiscaldata.treasury.gov/services/api/fiscal_service`
- Dataset endpoint used by this app: `/v2/accounting/od/avg_interest_rates`
