"""Download U.S. government interest-rate data from Treasury FiscalData.

When AZ_APP_CONFIG is set, the app uses Azure AD managed identity to read
runtime configuration from Azure App Configuration and uploads the downloaded
Treasury data to Azure Blob Storage. Without AZ_APP_CONFIG, it keeps the local
file behavior for development and diagnostics.

    python -m build.app.main --dataset avg_interest_rates --output rates.csv
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import ssl
from typing import Callable, Iterable, Protocol
from urllib.parse import urlencode
from urllib.request import Request, urlopen as stdlib_urlopen

FISCALDATA_BASE_URL = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service"
DEFAULT_AZURE_CONTAINER_NAME = "interest-data"
DEFAULT_AZURE_BLOB_NAME = "us_gov_interest_rates.csv"


@dataclass(frozen=True)
class Dataset:
    """FiscalData dataset configuration."""

    description: str
    path: str
    fields: tuple[str, ...]


@dataclass(frozen=True)
class DownloadPayload:
    """Downloaded response body and metadata."""

    body: bytes
    url: str
    content_type: str | None


@dataclass(frozen=True)
class DownloadResult:
    """Summary of a completed local download."""

    destination: Path
    url: str
    bytes_written: int
    content_type: str | None


@dataclass(frozen=True)
class AzureAppSettings:
    """Storage settings loaded from Azure App Configuration."""

    storage_account_name: str
    container_name: str = DEFAULT_AZURE_CONTAINER_NAME
    blob_name: str = DEFAULT_AZURE_BLOB_NAME


@dataclass(frozen=True)
class AzureUploadResult:
    """Summary of a completed Azure Blob upload."""

    account_url: str
    storage_account_name: str
    container_name: str
    blob_name: str
    source_url: str
    bytes_written: int
    content_type: str | None


class AppConfigClient(Protocol):
    def get_configuration_setting(self, key: str):
        ...


DATASETS: dict[str, Dataset] = {
    "avg_interest_rates": Dataset(
        description="Average interest rates on U.S. Treasury securities",
        path="/v2/accounting/od/avg_interest_rates",
        fields=(
            "record_date",
            "security_type_desc",
            "security_desc",
            "avg_interest_rate_amt",
            "record_fiscal_year",
            "record_fiscal_quarter",
            "record_calendar_year",
            "record_calendar_quarter",
            "record_calendar_month",
            "record_calendar_day",
        ),
    ),
}


def _require_dataset(name: str) -> Dataset:
    try:
        return DATASETS[name]
    except KeyError as exc:
        choices = ", ".join(sorted(DATASETS))
        raise ValueError(f"Unknown dataset '{name}'. Choose one of: {choices}") from exc


def _date_filters(start_date: str | None, end_date: str | None) -> str | None:
    filters: list[str] = []
    if start_date:
        filters.append(f"record_date:gte:{start_date}")
    if end_date:
        filters.append(f"record_date:lte:{end_date}")
    return ",".join(filters) if filters else None


def build_url(
    *,
    dataset: str,
    start_date: str | None = None,
    end_date: str | None = None,
    file_format: str = "csv",
    page_size: int = 10_000,
) -> str:
    """Build a Treasury FiscalData API URL for an interest-rate dataset."""

    dataset_config = _require_dataset(dataset)
    query: dict[str, str | int] = {
        "fields": ",".join(dataset_config.fields),
        "sort": "-record_date",
        "format": file_format,
        "page[size]": page_size,
    }
    filters = _date_filters(start_date, end_date)
    if filters:
        query["filter"] = filters
    return f"{FISCALDATA_BASE_URL}{dataset_config.path}?{urlencode(query)}"


def fetch_dataset(
    *,
    dataset: str,
    start_date: str | None = None,
    end_date: str | None = None,
    file_format: str = "csv",
    timeout: int = 30,
    verify_tls: bool = True,
    urlopen: Callable[..., object] = stdlib_urlopen,
) -> DownloadPayload:
    """Download an interest-rate dataset and return bytes plus response metadata."""

    url = build_url(
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        file_format=file_format,
    )
    request = Request(url, headers={"User-Agent": "us-gov-interest-downloader/1.0"})

    urlopen_kwargs = {}
    if not verify_tls:
        urlopen_kwargs["context"] = ssl._create_unverified_context()

    with urlopen(request, timeout=timeout, **urlopen_kwargs) as response:  # type: ignore[misc]
        body = response.read()
        content_type = None
        headers = getattr(response, "headers", None)
        if headers is not None:
            content_type = headers.get("Content-Type")

    return DownloadPayload(body=body, url=url, content_type=content_type)


def download_dataset(
    *,
    dataset: str,
    destination: str | Path,
    start_date: str | None = None,
    end_date: str | None = None,
    file_format: str = "csv",
    timeout: int = 30,
    verify_tls: bool = True,
    urlopen: Callable[..., object] = stdlib_urlopen,
) -> DownloadResult:
    """Download an interest-rate dataset and write it to ``destination``."""

    destination_path = Path(destination)
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    payload = fetch_dataset(
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        file_format=file_format,
        timeout=timeout,
        verify_tls=verify_tls,
        urlopen=urlopen,
    )
    destination_path.write_bytes(payload.body)
    return DownloadResult(
        destination=destination_path,
        url=payload.url,
        bytes_written=len(payload.body),
        content_type=payload.content_type,
    )


def normalize_app_config_endpoint(value: str) -> str:
    """Normalize AZ_APP_CONFIG to an Azure App Configuration endpoint URL."""

    endpoint = value.strip()
    if not endpoint:
        raise ValueError("AZ_APP_CONFIG is set but empty")
    if endpoint.startswith(("https://", "http://")):
        return endpoint.rstrip("/")
    return f"https://{endpoint.rstrip('/')}"


def create_managed_identity_credential():
    """Create the Azure AD credential used for App Configuration and Blob Storage."""

    try:
        from azure.identity import ManagedIdentityCredential
    except ImportError as exc:  # pragma: no cover - depends on deployment image deps
        raise RuntimeError(
            "Azure managed identity support requires the azure-identity package."
        ) from exc
    return ManagedIdentityCredential()


def create_app_config_client(endpoint: str, credential):
    """Create an Azure App Configuration client authenticated with Azure AD."""

    try:
        from azure.appconfiguration import AzureAppConfigurationClient
    except ImportError as exc:  # pragma: no cover - depends on deployment image deps
        raise RuntimeError(
            "Azure App Configuration support requires the azure-appconfiguration package."
        ) from exc
    return AzureAppConfigurationClient(endpoint, credential)


def create_blob_service_client(account_url: str, credential):
    """Create an Azure Blob service client authenticated with Azure AD."""

    try:
        from azure.storage.blob import BlobServiceClient
    except ImportError as exc:  # pragma: no cover - depends on deployment image deps
        raise RuntimeError(
            "Azure Blob Storage support requires the azure-storage-blob package."
        ) from exc
    return BlobServiceClient(account_url=account_url, credential=credential)


def _is_missing_config_key_error(exc: Exception) -> bool:
    if isinstance(exc, KeyError):
        return True
    try:
        from azure.core.exceptions import ResourceNotFoundError
    except ImportError:
        return False
    return isinstance(exc, ResourceNotFoundError)


def _read_optional_config(client: AppConfigClient, key: str, default: str) -> str:
    try:
        setting = client.get_configuration_setting(key=key)
    except Exception as exc:
        if _is_missing_config_key_error(exc):
            return default
        raise
    value = getattr(setting, "value", None)
    return str(value).strip() if value not in (None, "") else default


def _read_required_config(client: AppConfigClient, key: str) -> str:
    setting = client.get_configuration_setting(key=key)
    value = getattr(setting, "value", None)
    if value in (None, ""):
        raise ValueError(f"Azure App Configuration key '{key}' is required")
    return str(value).strip()


def load_azure_app_settings(client: AppConfigClient) -> AzureAppSettings:
    """Load storage settings from Azure App Configuration."""

    return AzureAppSettings(
        storage_account_name=_read_required_config(client, "storage_account_name"),
        container_name=_read_optional_config(
            client, "storage_container_name", DEFAULT_AZURE_CONTAINER_NAME
        ),
        blob_name=_read_optional_config(client, "storage_blob_name", DEFAULT_AZURE_BLOB_NAME),
    )


def _content_settings(content_type: str | None):
    if not content_type:
        return None
    try:
        from azure.storage.blob import ContentSettings
    except ImportError:
        return None
    return ContentSettings(content_type=content_type)


def upload_to_azure_blob(
    *,
    data: bytes,
    content_type: str | None,
    settings: AzureAppSettings,
    credential,
    blob_service_client_factory: Callable[..., object] = create_blob_service_client,
) -> AzureUploadResult:
    """Upload downloaded data to the configured Azure Storage account."""

    account_url = f"https://{settings.storage_account_name}.blob.core.windows.net"
    service_client = blob_service_client_factory(account_url, credential)
    blob_client = service_client.get_blob_client(
        container=settings.container_name,
        blob=settings.blob_name,
    )
    blob_client.upload_blob(
        data,
        overwrite=True,
        content_settings=_content_settings(content_type),
    )
    return AzureUploadResult(
        account_url=account_url,
        storage_account_name=settings.storage_account_name,
        container_name=settings.container_name,
        blob_name=settings.blob_name,
        source_url="",
        bytes_written=len(data),
        content_type=content_type,
    )


def run_with_azure_config(
    *,
    app_config_endpoint: str,
    dataset: str,
    start_date: str | None,
    end_date: str | None,
    file_format: str,
    timeout: int,
    verify_tls: bool,
    credential_factory: Callable[[], object] = create_managed_identity_credential,
    app_config_client_factory: Callable[..., AppConfigClient] = create_app_config_client,
    blob_service_client_factory: Callable[..., object] = create_blob_service_client,
    urlopen: Callable[..., object] = stdlib_urlopen,
) -> AzureUploadResult:
    """Load Azure configuration, download Treasury data, and upload it to Blob Storage."""

    credential = credential_factory()
    endpoint = normalize_app_config_endpoint(app_config_endpoint)
    app_config_client = app_config_client_factory(endpoint, credential)
    settings = load_azure_app_settings(app_config_client)
    payload = fetch_dataset(
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        file_format=file_format,
        timeout=timeout,
        verify_tls=verify_tls,
        urlopen=urlopen,
    )
    upload_result = upload_to_azure_blob(
        data=payload.body,
        content_type=payload.content_type,
        settings=settings,
        credential=credential,
        blob_service_client_factory=blob_service_client_factory,
    )
    return AzureUploadResult(
        account_url=upload_result.account_url,
        storage_account_name=upload_result.storage_account_name,
        container_name=upload_result.container_name,
        blob_name=upload_result.blob_name,
        source_url=payload.url,
        bytes_written=upload_result.bytes_written,
        content_type=upload_result.content_type,
    )


def dataset_help_lines() -> Iterable[str]:
    for name, config in sorted(DATASETS.items()):
        yield f"  {name}: {config.description}"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download U.S. government interest-rate data from Treasury FiscalData."
    )
    parser.add_argument(
        "--dataset",
        choices=sorted(DATASETS),
        default="avg_interest_rates",
        help="Dataset to download. Available: " + "; ".join(dataset_help_lines()),
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=Path("data/us_gov_interest_rates.csv"),
        help="Destination file path for local mode. Defaults to data/us_gov_interest_rates.csv.",
    )
    parser.add_argument("--start-date", help="Optional inclusive start date, YYYY-MM-DD.")
    parser.add_argument("--end-date", help="Optional inclusive end date, YYYY-MM-DD.")
    parser.add_argument(
        "--format",
        choices=("csv", "json"),
        default="csv",
        dest="file_format",
        help="Download format. Defaults to csv.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=30,
        help="Network timeout in seconds. Defaults to 30.",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="Disable TLS certificate verification. Use only behind trusted corporate proxies or for diagnostics.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        app_config_endpoint = os.environ.get("AZ_APP_CONFIG")
        if app_config_endpoint:
            result = run_with_azure_config(
                app_config_endpoint=app_config_endpoint,
                dataset=args.dataset,
                start_date=args.start_date,
                end_date=args.end_date,
                file_format=args.file_format,
                timeout=args.timeout,
                verify_tls=not args.insecure,
            )
            print(
                f"Uploaded {result.bytes_written} bytes to "
                f"{result.account_url}/{result.container_name}/{result.blob_name}"
            )
            print(f"Source: {result.source_url}")
            return 0

        result = download_dataset(
            dataset=args.dataset,
            destination=args.output,
            start_date=args.start_date,
            end_date=args.end_date,
            file_format=args.file_format,
            timeout=args.timeout,
            verify_tls=not args.insecure,
        )
    except Exception as exc:  # pragma: no cover - CLI presentation only
        print(f"Download failed: {exc}")
        return 1

    print(f"Downloaded {result.bytes_written} bytes to {result.destination}")
    print(f"Source: {result.url}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
