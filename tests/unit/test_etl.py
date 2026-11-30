"""Unit tests for ``myetl.etl``, offline on the recorded fixtures."""

import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest
from recorded_responses import RecordedFixtureFetcher

from myetl.etl import EtlSettings, run_etl
from myetl.extract import CACHE_DIRECTORY_VARIABLE, SourceUnavailableError
from myetl.http_client import FetchError
from myetl.load import OUTPUT_DIRECTORY_VARIABLE

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
ONE_HOUR_LATER = datetime(2026, 11, 30, 13, 0, tzinfo=UTC)

#: Rows of the output from the fixtures: 29 countries x 2000-2017.
FIXTURE_ROW_COUNT = 29 * 18


def fixed_clock() -> datetime:
    """Return :data:`NOW`."""
    return NOW


def failing_fetcher(url: str) -> bytes:
    """Fail every download, as when the network is down."""
    raise FetchError(url, "network down")


@pytest.fixture
def settings(tmp_path: Path) -> EtlSettings:
    """Settings with the cache and output in a temporary directory."""
    return EtlSettings(tmp_path / "cache", tmp_path / "output")


# --------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------


def test_settings_come_from_environment() -> None:
    environment = {
        CACHE_DIRECTORY_VARIABLE: "/srv/cache",
        OUTPUT_DIRECTORY_VARIABLE: "/srv/output",
    }

    settings = EtlSettings.from_environment(environment)

    assert settings.cache_directory == Path("/srv/cache")
    assert settings.output_path == Path("/srv/output/myetl.csv")


# --------------------------------------------------------------------
# Run
# --------------------------------------------------------------------


def test_run_writes_csv_with_header_and_grid_rows(
    settings: EtlSettings,
) -> None:
    run_etl(settings, RecordedFixtureFetcher(), fixed_clock)

    csv_lines = settings.output_path.read_text(encoding="utf-8").splitlines()
    assert csv_lines[0].startswith("country_iso3,country_name,year,")
    assert len(csv_lines) == 1 + FIXTURE_ROW_COUNT


def test_second_run_within_a_day_fetches_nothing(
    settings: EtlSettings,
) -> None:
    fixture_fetcher = RecordedFixtureFetcher()
    run_etl(settings, fixture_fetcher, fixed_clock)
    first_run_request_count = len(fixture_fetcher.requested_urls)

    run_etl(settings, fixture_fetcher, lambda: ONE_HOUR_LATER)

    assert len(fixture_fetcher.requested_urls) == first_run_request_count


def test_unavailable_source_writes_no_csv(settings: EtlSettings) -> None:
    with pytest.raises(SourceUnavailableError, match="owid"):
        run_etl(settings, failing_fetcher, fixed_clock)

    assert not settings.output_path.exists()


def test_failed_run_keeps_previous_csv(settings: EtlSettings) -> None:
    settings.output_path.parent.mkdir(parents=True)
    settings.output_path.write_bytes(b"previous\n")

    with pytest.raises(SourceUnavailableError):
        run_etl(settings, failing_fetcher, fixed_clock)

    assert settings.output_path.read_bytes() == b"previous\n"


def test_run_logs_each_stage(
    settings: EtlSettings, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="myetl.etl"):
        run_etl(settings, RecordedFixtureFetcher(), fixed_clock)

    stage_messages = [
        record.getMessage()
        for record in caplog.records
        if record.name == "myetl.etl"
    ]
    assert stage_messages == [
        "Extracting 3 sources",
        "Transforming 3 snapshots",
        f"Output: {FIXTURE_ROW_COUNT} rows, 24 columns",
        f"Wrote {settings.output_path}",
    ]
