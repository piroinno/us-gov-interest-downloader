"""Download U.S. government interest-rate data from Treasury FiscalData.

The module exposes small testable functions plus a command-line interface:

    python -m build.app.main --dataset avg_interest_rates --output rates.csv
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import ssl
from typing import Callable, Iterable
from urllib.parse import urlencode
from urllib.request import Request, urlopen as stdlib_urlopen

FISCALDATA_BASE_URL = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service"


@dataclass(frozen=True)
class Dataset:
    """FiscalData dataset configuration."""

    description: str
    path: str
    fields: tuple[str, ...]


@dataclass(frozen=True)
class DownloadResult:
    """Summary of a completed download."""

    destination: Path
    url: str
    bytes_written: int
    content_type: str | None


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

    destination_path.write_bytes(body)
    return DownloadResult(
        destination=destination_path,
        url=url,
        bytes_written=len(body),
        content_type=content_type,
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
        help="Destination file path. Defaults to data/us_gov_interest_rates.csv.",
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
