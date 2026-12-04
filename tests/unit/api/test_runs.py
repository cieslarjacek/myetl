"""Unit tests for ``myetl.api.runs``.

Jobs are small fakes that log a line, fail, or wait for an event, so
the tests control when a run ends.
"""

import logging
import pickle
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from myetl.api.runs import (
    RunRegistry,
    RunStatus,
    RunView,
    UnknownRunError,
)
from myetl.extract import SourceUnavailableError

#: Longest wait for a run to finish before a test fails, in seconds.
FINISH_TIMEOUT_SECONDS = 5.0
STARTED_AT = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)

_job_logger = logging.getLogger("myetl.tests.job")


def log_progress() -> None:
    """A job that logs one line and succeeds."""
    _job_logger.info("progress")


def fail_with_unavailable_source() -> None:
    """A job whose source is unavailable."""
    raise SourceUnavailableError("eurostat", "HTTP 307")


def fail_with_bug() -> None:
    """A job that fails with an unexpected error."""
    raise RuntimeError("bug in the job")


class GatedJob:
    """A job that logs, then waits until the test releases it."""

    def __init__(self) -> None:
        self.release = threading.Event()

    def __call__(self) -> None:
        _job_logger.info("waiting")
        self.release.wait(FINISH_TIMEOUT_SECONDS)
        _job_logger.info("released")


def wait_for_finish(run_registry: RunRegistry, run_id: str) -> RunView:
    """Return the run once it is no longer running."""
    deadline = time.monotonic() + FINISH_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        run_view = run_registry.view_run(run_id)
        if run_view.status is not RunStatus.RUNNING:
            return run_view
        time.sleep(0.01)
    raise AssertionError(f"run {run_id} still running")


def wait_for_log_lines(
    run_registry: RunRegistry, run_id: str, line_count: int
) -> None:
    """Wait until the run has logged ``line_count`` lines."""
    deadline = time.monotonic() + FINISH_TIMEOUT_SECONDS
    while run_registry.view_run(run_id).next_log_offset < line_count:
        if time.monotonic() > deadline:
            raise AssertionError(f"run {run_id} logged too little")
        time.sleep(0.01)


def create_registry(
    run_job: Callable[[], None], max_kept_runs: int = 20
) -> RunRegistry:
    """Return a registry with a fixed clock."""
    return RunRegistry(
        run_job, clock=lambda: STARTED_AT, max_kept_runs=max_kept_runs
    )


# --------------------------------------------------------------------
# Running
# --------------------------------------------------------------------


def test_run_succeeds_and_keeps_its_log() -> None:
    run_registry = create_registry(log_progress)

    run_view = wait_for_finish(run_registry, run_registry.start_run())

    assert run_view.status is RunStatus.SUCCEEDED
    assert run_view.log_lines[-1].endswith("INFO myetl.tests.job: progress")
    assert (run_view.started_at, run_view.finished_at) == (
        STARTED_AT,
        STARTED_AT,
    )


def test_start_while_running_returns_running_run() -> None:
    gated_job = GatedJob()
    run_registry = create_registry(gated_job)
    first_run_id = run_registry.start_run()

    second_run_id = run_registry.start_run()
    gated_job.release.set()

    assert second_run_id == first_run_id
    wait_for_finish(run_registry, first_run_id)


def test_start_after_finish_starts_new_run() -> None:
    run_registry = create_registry(log_progress)
    first_run_id = run_registry.start_run()
    wait_for_finish(run_registry, first_run_id)

    second_run_id = run_registry.start_run()

    assert second_run_id != first_run_id
    wait_for_finish(run_registry, second_run_id)


def test_unavailable_source_fails_with_one_line() -> None:
    run_registry = create_registry(fail_with_unavailable_source)

    run_view = wait_for_finish(run_registry, run_registry.start_run())

    assert run_view.status is RunStatus.FAILED
    (failure_line,) = run_view.log_lines
    assert "ETL run failed: eurostat unavailable: HTTP 307" in failure_line


def test_unexpected_error_fails_with_traceback_in_log() -> None:
    run_registry = create_registry(fail_with_bug)

    run_view = wait_for_finish(run_registry, run_registry.start_run())

    assert run_view.status is RunStatus.FAILED
    assert "Traceback (most recent call last):" in run_view.log_lines
    assert run_view.log_lines[-1] == "RuntimeError: bug in the job"


# --------------------------------------------------------------------
# Log
# --------------------------------------------------------------------


def test_log_offset_returns_only_later_lines() -> None:
    gated_job = GatedJob()
    run_registry = create_registry(gated_job)
    run_id = run_registry.start_run()
    wait_for_log_lines(run_registry, run_id, line_count=1)
    first_view = run_registry.view_run(run_id)

    gated_job.release.set()
    wait_for_finish(run_registry, run_id)
    later_view = run_registry.view_run(run_id, first_view.next_log_offset)

    assert [line.rsplit(": ", 1)[-1] for line in later_view.log_lines] == [
        "released"
    ]
    assert later_view.next_log_offset == 2


def test_logger_level_is_restored_after_run() -> None:
    myetl_logger = logging.getLogger("myetl")
    level_before = myetl_logger.level
    run_registry = create_registry(log_progress)

    wait_for_finish(run_registry, run_registry.start_run())

    assert myetl_logger.level == level_before


def test_records_of_other_threads_are_not_captured() -> None:
    gated_job = GatedJob()
    run_registry = create_registry(gated_job)
    run_id = run_registry.start_run()
    wait_for_log_lines(run_registry, run_id, line_count=1)

    _job_logger.info("from another thread")
    gated_job.release.set()
    run_view = wait_for_finish(run_registry, run_id)

    assert not any("another thread" in line for line in run_view.log_lines)


# --------------------------------------------------------------------
# Kept runs
# --------------------------------------------------------------------


def test_unknown_run_fails() -> None:
    run_registry = create_registry(log_progress)

    with pytest.raises(UnknownRunError, match="no run with ID 'missing'"):
        run_registry.view_run("missing")


def test_oldest_finished_runs_are_forgotten() -> None:
    run_registry = create_registry(log_progress, max_kept_runs=2)
    run_ids = []
    for _ in range(3):
        run_ids.append(run_registry.start_run())
        wait_for_finish(run_registry, run_ids[-1])

    with pytest.raises(UnknownRunError):
        run_registry.view_run(run_ids[0])
    assert run_registry.view_run(run_ids[2]).status is RunStatus.SUCCEEDED


def test_unknown_run_error_survives_pickling() -> None:
    error = UnknownRunError("missing")

    # Safe: the bytes come from ``pickle.dumps`` one call earlier.
    restored = pickle.loads(pickle.dumps(error))  # noqa: S301

    assert str(restored) == str(error)
