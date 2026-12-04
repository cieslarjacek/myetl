"""Unit tests for ``myetl.__main__``, run offline."""

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path

import pytest
from recorded_responses import RecordedFixtureFetcher

from myetl.__main__ import ExitCode, main
from myetl.extract import CACHE_DIRECTORY_VARIABLE
from myetl.http_client import Fetcher, FetchError
from myetl.load import OUTPUT_DIRECTORY_VARIABLE, OUTPUT_FILE_NAME


def open_fetcher(
    url_fetcher: Fetcher,
) -> Callable[[], AbstractContextManager[Fetcher]]:
    """Return a factory that opens ``url_fetcher`` as a context."""
    return lambda: nullcontext(url_fetcher)


def failing_fetcher(url: str) -> bytes:
    """Fail every download, as when the network is down."""
    raise FetchError(url, "network down")


def broken_fetcher(url: str) -> bytes:
    """Fail with an error the pipeline does not expect."""
    raise RuntimeError(f"bug while fetching {url}")


@pytest.fixture
def environment(tmp_path: Path) -> dict[str, str]:
    """Environment with cache and output in a temporary directory."""
    return {
        CACHE_DIRECTORY_VARIABLE: str(tmp_path / "cache"),
        OUTPUT_DIRECTORY_VARIABLE: str(tmp_path / "output"),
    }


def test_run_writes_csv_to_output_directory_from_environment(
    environment: dict[str, str], tmp_path: Path
) -> None:
    exit_code = main([], environment, open_fetcher(RecordedFixtureFetcher()))

    assert exit_code is ExitCode.SUCCESS
    assert (tmp_path / "output" / OUTPUT_FILE_NAME).exists()


def test_output_dir_argument_overrides_environment(
    environment: dict[str, str], tmp_path: Path
) -> None:
    output_directory = tmp_path / "elsewhere"

    main(
        ["--output-dir", str(output_directory)],
        environment,
        open_fetcher(RecordedFixtureFetcher()),
    )

    assert (output_directory / OUTPUT_FILE_NAME).exists()
    assert not (tmp_path / "output").exists()


def test_unavailable_source_fails_with_message(
    environment: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger="myetl"):
        exit_code = main([], environment, open_fetcher(failing_fetcher))

    assert exit_code is ExitCode.FAILURE
    assert "ETL run failed: owid" in caplog.text


def test_unexpected_error_fails_with_traceback(
    environment: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger="myetl"):
        exit_code = main([], environment, open_fetcher(broken_fetcher))

    assert exit_code is ExitCode.FAILURE
    (failure_record,) = caplog.records
    assert failure_record.exc_info is not None
    assert "bug while fetching" in caplog.text


def test_help_names_both_directory_variables(
    environment: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["--help"], environment, open_fetcher(RecordedFixtureFetcher()))

    help_text = capsys.readouterr().out
    assert raised.value.code == 0
    assert (
        "MYETL_CACHE_DIR   snapshot cache (default: data/cache)" in help_text
    )
    assert "MYETL_OUTPUT_DIR" in help_text
