import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlparse

from build.app.main import DATASETS, build_url, download_dataset


class FakeResponse:
    def __init__(self, body: bytes, content_type: str = "text/csv"):
        self.body = body
        self.headers = {"Content-Type": content_type}

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self):
        return self.body


class InterestDownloaderTests(unittest.TestCase):
    def test_build_url_targets_fiscaldata_dataset_with_date_filters(self):
        url = build_url(
            dataset="avg_interest_rates",
            start_date="2026-01-01",
            end_date="2026-06-30",
            file_format="csv",
        )

        parsed = urlparse(url)
        query = parse_qs(parsed.query)

        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(parsed.netloc, "api.fiscaldata.treasury.gov")
        self.assertTrue(parsed.path.endswith(DATASETS["avg_interest_rates"].path))
        self.assertEqual(query["format"], ["csv"])
        self.assertEqual(query["sort"], ["-record_date"])
        self.assertEqual(
            query["filter"],
            ["record_date:gte:2026-01-01,record_date:lte:2026-06-30"],
        )
        self.assertIn("record_date", query["fields"][0])
        self.assertIn("avg_interest_rate_amt", query["fields"][0])

    def test_build_url_rejects_unknown_dataset(self):
        with self.assertRaisesRegex(ValueError, "Unknown dataset"):
            build_url(dataset="mortgage_rates", start_date=None, end_date=None)

    def test_download_dataset_writes_response_body_to_destination(self):
        requested_urls = []

        def fake_urlopen(url, timeout, **kwargs):
            requested_urls.append((getattr(url, "full_url", url), timeout, kwargs))
            return FakeResponse(b"record_date,avg_interest_rate_amt\n2026-06-30,4.250\n")

        with TemporaryDirectory() as temp_dir:
            destination = Path(temp_dir) / "rates.csv"

            result = download_dataset(
                dataset="avg_interest_rates",
                destination=destination,
                start_date="2026-06-01",
                end_date="2026-06-30",
                urlopen=fake_urlopen,
            )

            self.assertEqual(destination.read_text(), "record_date,avg_interest_rate_amt\n2026-06-30,4.250\n")
            self.assertEqual(result.destination, destination)
            self.assertEqual(result.bytes_written, len(destination.read_bytes()))
            self.assertIn("avg_interest_rates", requested_urls[0][0])
            self.assertEqual(requested_urls[0][1], 30)
            self.assertEqual(requested_urls[0][2], {})

    def test_download_dataset_can_disable_tls_verification_explicitly(self):
        captured_kwargs = []

        def fake_urlopen(url, timeout, **kwargs):
            captured_kwargs.append(kwargs)
            return FakeResponse(b"record_date,avg_interest_rate_amt\n")

        with TemporaryDirectory() as temp_dir:
            download_dataset(
                dataset="avg_interest_rates",
                destination=Path(temp_dir) / "rates.csv",
                verify_tls=False,
                urlopen=fake_urlopen,
            )

        self.assertIn("context", captured_kwargs[0])
        self.assertFalse(captured_kwargs[0]["context"].check_hostname)


if __name__ == "__main__":
    unittest.main()
