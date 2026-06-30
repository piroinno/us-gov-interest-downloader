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


class FakeConfigSetting:
    def __init__(self, value):
        self.value = value


class FakeAppConfigClient:
    def __init__(self, values):
        self.values = values
        self.requested_keys = []

    def get_configuration_setting(self, key):
        self.requested_keys.append(key)
        if key not in self.values:
            raise KeyError(key)
        return FakeConfigSetting(self.values[key])


class FakeBlobClient:
    def __init__(self):
        self.uploads = []

    def upload_blob(self, data, overwrite, content_settings=None):
        self.uploads.append(
            {
                "data": data,
                "overwrite": overwrite,
                "content_settings": content_settings,
            }
        )


class FakeBlobServiceClient:
    def __init__(self):
        self.requested = []
        self.blob_client = FakeBlobClient()

    def get_blob_client(self, container, blob):
        self.requested.append((container, blob))
        return self.blob_client


class AzureIntegrationTests(unittest.TestCase):
    def test_normalize_app_config_endpoint_accepts_host_env_var(self):
        from build.app.main import normalize_app_config_endpoint

        self.assertEqual(
            normalize_app_config_endpoint("example.azconfig.io"),
            "https://example.azconfig.io",
        )
        self.assertEqual(
            normalize_app_config_endpoint("https://example.azconfig.io"),
            "https://example.azconfig.io",
        )

    def test_load_azure_app_settings_reads_storage_configuration(self):
        from build.app.main import load_azure_app_settings

        fake_client = FakeAppConfigClient(
            {
                "storage_account_name": "intereststorage",
                "storage_container_name": "treasury-data",
                "storage_blob_name": "rates/latest.csv",
            }
        )

        settings = load_azure_app_settings(fake_client)

        self.assertEqual(settings.storage_account_name, "intereststorage")
        self.assertEqual(settings.container_name, "treasury-data")
        self.assertEqual(settings.blob_name, "rates/latest.csv")
        self.assertEqual(
            fake_client.requested_keys,
            ["storage_account_name", "storage_container_name", "storage_blob_name"],
        )


    def test_optional_app_config_keys_default_when_missing(self):
        from build.app.main import load_azure_app_settings

        settings = load_azure_app_settings(
            FakeAppConfigClient({"storage_account_name": "intereststorage"})
        )

        self.assertEqual(settings.container_name, "interest-data")
        self.assertEqual(settings.blob_name, "us_gov_interest_rates.csv")

    def test_optional_app_config_read_errors_are_not_silently_defaulted(self):
        from build.app.main import load_azure_app_settings

        class FailingOptionalConfigClient(FakeAppConfigClient):
            def get_configuration_setting(self, key):
                if key == "storage_account_name":
                    return FakeConfigSetting("intereststorage")
                raise PermissionError("not authorized")

        with self.assertRaises(PermissionError):
            load_azure_app_settings(FailingOptionalConfigClient({}))

    def test_upload_to_azure_blob_uses_storage_account_from_app_config(self):
        from build.app.main import AzureAppSettings, upload_to_azure_blob

        fake_service = FakeBlobServiceClient()
        created_clients = []

        def fake_blob_service_client_factory(account_url, credential):
            created_clients.append((account_url, credential))
            return fake_service

        credential = object()
        result = upload_to_azure_blob(
            data=b"record_date,avg_interest_rate_amt\n",
            content_type="text/csv",
            settings=AzureAppSettings(
                storage_account_name="intereststorage",
                container_name="treasury-data",
                blob_name="rates/latest.csv",
            ),
            credential=credential,
            blob_service_client_factory=fake_blob_service_client_factory,
        )

        self.assertEqual(
            created_clients,
            [("https://intereststorage.blob.core.windows.net", credential)],
        )
        self.assertEqual(fake_service.requested, [("treasury-data", "rates/latest.csv")])
        self.assertEqual(fake_service.blob_client.uploads[0]["data"], b"record_date,avg_interest_rate_amt\n")
        self.assertTrue(fake_service.blob_client.uploads[0]["overwrite"])
        self.assertEqual(result.account_url, "https://intereststorage.blob.core.windows.net")
        self.assertEqual(result.bytes_written, len(b"record_date,avg_interest_rate_amt\n"))

    def test_run_with_azure_config_downloads_and_uploads_without_local_file(self):
        from build.app.main import run_with_azure_config

        fake_config = FakeAppConfigClient({"storage_account_name": "intereststorage"})
        fake_service = FakeBlobServiceClient()
        credentials = []

        def fake_credential_factory():
            credential = object()
            credentials.append(credential)
            return credential

        def fake_app_config_client_factory(endpoint, credential):
            self.assertEqual(endpoint, "https://example.azconfig.io")
            self.assertIs(credential, credentials[0])
            return fake_config

        def fake_blob_service_client_factory(account_url, credential):
            self.assertEqual(account_url, "https://intereststorage.blob.core.windows.net")
            self.assertIs(credential, credentials[0])
            return fake_service

        def fake_urlopen(url, timeout, **kwargs):
            return FakeResponse(b"record_date,avg_interest_rate_amt\n", "text/csv")

        result = run_with_azure_config(
            app_config_endpoint="example.azconfig.io",
            dataset="avg_interest_rates",
            start_date=None,
            end_date=None,
            file_format="csv",
            timeout=30,
            verify_tls=True,
            credential_factory=fake_credential_factory,
            app_config_client_factory=fake_app_config_client_factory,
            blob_service_client_factory=fake_blob_service_client_factory,
            urlopen=fake_urlopen,
        )

        self.assertEqual(result.storage_account_name, "intereststorage")
        self.assertEqual(result.container_name, "interest-data")
        self.assertEqual(result.blob_name, "us_gov_interest_rates.csv")
        self.assertEqual(fake_service.requested, [("interest-data", "us_gov_interest_rates.csv")])


if __name__ == "__main__":
    unittest.main()
