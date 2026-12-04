"""Unit tests for ``myetl.api.app``, offline.

Runs use the fake fetcher that serves the recorded fixtures, with the
cache and output in a temporary directory.
"""

import re
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from recorded_responses import RecordedFixtureFetcher

from myetl.api import create_app
from myetl.etl import FetcherFactory
from myetl.extract import CACHE_DIRECTORY_VARIABLE
from myetl.http_client import Fetcher, FetchError
from myetl.load import OUTPUT_DIRECTORY_VARIABLE

#: Longest wait for a run to finish before a test fails, in seconds.
FINISH_TIMEOUT_SECONDS = 10.0
DOWNLOAD_NAME = re.compile(r'filename="myetl-\d{4}-\d{2}-\d{2}\.csv"')

type RunBody = dict[str, Any]


def failing_fetcher(url: str) -> bytes:
    """Fail every download, as when the network is down."""
    raise FetchError(url, "network down")


def create_client(
    tmp_path: Path, fetcher_factory: FetcherFactory
) -> TestClient:
    """Return a client of an app with its files in ``tmp_path``."""
    environment = {
        CACHE_DIRECTORY_VARIABLE: str(tmp_path / "cache"),
        OUTPUT_DIRECTORY_VARIABLE: str(tmp_path / "output"),
    }
    return TestClient(create_app(environment, fetcher_factory))


def open_fixtures() -> nullcontext[Fetcher]:
    """Open the fetcher that serves the recorded fixtures."""
    return nullcontext(RecordedFixtureFetcher())


class GatedFixtures:
    """Opens the fixture fetcher only after the test releases it."""

    def __init__(self) -> None:
        self.release = threading.Event()

    @contextmanager
    def __call__(self) -> Iterator[Fetcher]:
        """Wait for the release, then serve the recorded fixtures."""
        self.release.wait(FINISH_TIMEOUT_SECONDS)
        yield RecordedFixtureFetcher()


def wait_for_finish(client: TestClient, run_id: str) -> RunBody:
    """Poll the run, as the Shiny app does, until it is finished."""
    deadline = time.monotonic() + FINISH_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        run_body: RunBody = client.get(f"/runs/{run_id}").json()
        if run_body["status"] != "running":
            return run_body
        time.sleep(0.02)
    raise AssertionError(f"run {run_id} still running")


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    """Client of an app whose runs read the recorded fixtures."""
    return create_client(tmp_path, open_fixtures)


# --------------------------------------------------------------------
# Health and output
# --------------------------------------------------------------------


def test_health_answers_ok(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_output_before_any_run_is_not_found(client: TestClient) -> None:
    response = client.get("/output")

    assert response.status_code == 404


def test_output_after_run_is_csv_named_by_date(client: TestClient) -> None:
    run_id = client.post("/runs").json()["run_id"]
    wait_for_finish(client, run_id)

    response = client.get("/output")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert DOWNLOAD_NAME.search(response.headers["content-disposition"])
    assert response.text.startswith("country_iso3,country_name,year,")


# --------------------------------------------------------------------
# Runs
# --------------------------------------------------------------------


def test_start_answers_accepted_with_location(client: TestClient) -> None:
    response = client.post("/runs")

    run_id = response.json()["run_id"]
    assert response.status_code == 202
    assert response.headers["location"] == f"/runs/{run_id}"
    wait_for_finish(client, run_id)


def test_start_answers_only_run_id_and_status(client: TestClient) -> None:
    response = client.post("/runs")

    run_body = response.json()
    assert set(run_body) == {"run_id", "status"}
    wait_for_finish(client, run_body["run_id"])


def test_run_succeeds_with_its_log(client: TestClient) -> None:
    run_id = client.post("/runs").json()["run_id"]

    run_body = wait_for_finish(client, run_id)

    assert run_body["status"] == "succeeded"
    assert run_body["finished_at"] is not None
    assert run_body["log_lines"][0].endswith("Extracting 3 sources")
    assert "myetl.etl: Wrote" in run_body["log_lines"][-1]


def test_log_offset_returns_only_later_lines(client: TestClient) -> None:
    run_id = client.post("/runs").json()["run_id"]
    full_body = wait_for_finish(client, run_id)
    line_count = full_body["next_log_offset"]

    later_body = client.get(
        f"/runs/{run_id}", params={"log_offset": line_count - 1}
    ).json()

    assert later_body["log_lines"] == full_body["log_lines"][-1:]


def test_start_during_run_joins_it(tmp_path: Path) -> None:
    gated_fixtures = GatedFixtures()
    client = create_client(tmp_path, gated_fixtures)
    first_run_id = client.post("/runs").json()["run_id"]

    second_body = client.post("/runs").json()
    gated_fixtures.release.set()

    assert second_body == {"run_id": first_run_id, "status": "running"}
    wait_for_finish(client, first_run_id)


def test_failed_run_reports_why(tmp_path: Path) -> None:
    client = create_client(tmp_path, lambda: nullcontext(failing_fetcher))
    run_id = client.post("/runs").json()["run_id"]

    run_body = wait_for_finish(client, run_id)

    assert run_body["status"] == "failed"
    assert "ETL run failed: owid unavailable" in run_body["log_lines"][-1]
    assert client.get("/output").status_code == 404


def test_unknown_run_is_not_found(client: TestClient) -> None:
    response = client.get("/runs/missing")

    assert response.status_code == 404
    assert response.json() == {"detail": "no run with ID 'missing'"}


def test_negative_log_offset_is_rejected(client: TestClient) -> None:
    response = client.get("/runs/missing", params={"log_offset": -1})

    assert response.status_code == 422
