"""ETL runs started through the API: one at a time, in a thread.

A run executes in its own worker thread, so the API keeps answering
while it works. While a run is going, starting another returns the
running one: users who press "Run ETL" together watch the same run.
Each run keeps its own log: the ``myetl`` log records of its thread,
which is named after the run ID. Runs live in memory; the oldest
finished ones are forgotten.
"""

__all__ = [
    "CAPTURED_LOGGER",
    "MAX_KEPT_RUNS",
    "RunRegistry",
    "RunStatus",
    "RunStatusView",
    "RunView",
    "UnknownRunError",
]

import enum
import logging
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from myetl.etl import LOG_FORMAT
from myetl.extract import Clock, SourceUnavailableError, utc_now

#: Runs kept in memory, finished or not.
MAX_KEPT_RUNS: Final[int] = 20

#: Logger whose records, and those of its children, form a run's log.
CAPTURED_LOGGER: Final[str] = "myetl"

_logger = logging.getLogger(__name__)


class RunStatus(enum.StrEnum):
    """Where a run stands."""

    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class UnknownRunError(LookupError):
    """No run has the requested ID, or it was forgotten.

    Attributes:
        run_id: The requested run ID.
    """

    def __init__(self, run_id: str) -> None:
        """Keep the requested run ID.

        Args:
            run_id: The requested run ID.
        """
        super().__init__(run_id)
        self.run_id = run_id

    def __str__(self) -> str:
        """Return the message naming the run ID."""
        return f"no run with ID {self.run_id!r}"


@dataclass(frozen=True, slots=True)
class RunStatusView:
    """Which run it is and where it stands, without times or log.

    Attributes:
        run_id: ID of the run.
        status: Where the run stands.
    """

    run_id: str
    status: RunStatus


@dataclass(frozen=True, slots=True)
class RunView(RunStatusView):
    """A run as it stands when asked, with part of its log.

    Attributes:
        run_id: ID of the run.
        status: Where the run stands.
        started_at: When the run started (UTC).
        finished_at: When the run finished (UTC); ``None`` while
            running.
        log_lines: Log lines from the requested offset on.
        next_log_offset: Offset to ask for next: the number of log
            lines so far.
    """

    started_at: datetime
    finished_at: datetime | None
    log_lines: tuple[str, ...]
    next_log_offset: int


class _Run:
    """A run's changing state; only read or changed under a lock."""

    __slots__ = ("finished_at", "log_lines", "run_id", "started_at", "status")

    def __init__(self, run_id: str, started_at: datetime) -> None:
        """Start the record of a running run."""
        self.run_id = run_id
        self.started_at = started_at
        self.status = RunStatus.RUNNING
        self.finished_at: datetime | None = None
        self.log_lines: list[str] = []


class _RunLogHandler(logging.Handler):
    """Appends the log records of a run's thread to the run's log."""

    def __init__(
        self, run: _Run, run_lock: threading.Lock, log_format: str
    ) -> None:
        """Collect the records of the thread named after ``run``.

        Args:
            run: The run whose log is filled; its thread is named after
                its ID.
            run_lock: Lock that guards ``run``.
            log_format: Format of a log line.
        """
        super().__init__()
        self.setFormatter(logging.Formatter(log_format))
        self._run = run
        self._run_lock = run_lock

    def emit(self, record: logging.LogRecord) -> None:
        """Append the record's lines if the run's thread logged it."""
        if record.threadName != self._run.run_id:
            return
        record_lines = self.format(record).splitlines()
        with self._run_lock:
            self._run.log_lines.extend(record_lines)


class RunRegistry:
    """Starts ETL runs one at a time and keeps their status and log."""

    def __init__(
        self,
        run_job: Callable[[], None],
        clock: Clock = utc_now,
        max_kept_runs: int = MAX_KEPT_RUNS,
        captured_logger: str = CAPTURED_LOGGER,
        log_format: str = LOG_FORMAT,
    ) -> None:
        """Prepare a registry with no runs.

        Args:
            run_job: Runs the ETL once; raises if the run fails.
            clock: Returns the current time when called.
            max_kept_runs: Runs kept in memory.
            captured_logger: Name of the logger whose records, and
                those of its children, form a run's log.
            log_format: Format of a run's log lines.
        """
        self._run_job = run_job
        self._clock = clock
        self._max_kept_runs = max_kept_runs
        self._captured_logger = logging.getLogger(captured_logger)
        self._log_format = log_format
        self._lock = threading.Lock()
        self._runs: dict[str, _Run] = {}
        self._active_run_id: str | None = None

    def start_run(self) -> str:
        """Start a run, or return the one in progress.

        Returns:
            ID of the new run, or of the run already in progress.
        """
        with self._lock:
            if self._active_run_id is not None:
                return self._active_run_id
            run = _Run(uuid.uuid4().hex, self._clock())
            self._runs[run.run_id] = run
            self._active_run_id = run.run_id
            self._forget_oldest_finished_runs()

        log_handler = _RunLogHandler(run, self._lock, self._log_format)
        threading.Thread(
            target=self._execute,
            args=(run, log_handler),
            name=run.run_id,
            daemon=True,
        ).start()
        return run.run_id

    def view_run(self, run_id: str, log_offset: int = 0) -> RunView:
        """Return a run as it stands, with its log from an offset on.

        Args:
            run_id: ID of the run.
            log_offset: First log line to return; 0 for the whole log.

        Returns:
            The run's status, times and log lines.

        Raises:
            UnknownRunError: If no run has this ID.
        """
        with self._lock:
            run = self._runs.get(run_id)
            if run is None:
                raise UnknownRunError(run_id)
            return RunView(
                run_id=run.run_id,
                status=run.status,
                started_at=run.started_at,
                finished_at=run.finished_at,
                log_lines=tuple(run.log_lines[log_offset:]),
                next_log_offset=len(run.log_lines),
            )

    def _execute(self, run: _Run, log_handler: _RunLogHandler) -> None:
        """Run the job in this thread and record how it ended.

        For the run's duration the captured logger passes INFO records,
        whatever the server configured; only one run is active at a
        time, so restoring its level afterwards is safe.

        Args:
            run: The run executed in this thread.
            log_handler: Collects the run's log while it executes.
        """
        previous_level = self._captured_logger.level
        self._captured_logger.setLevel(logging.INFO)
        self._captured_logger.addHandler(log_handler)
        try:
            final_status = self._run_job_to_status()
        finally:
            self._captured_logger.removeHandler(log_handler)
            self._captured_logger.setLevel(previous_level)

        with self._lock:
            run.status = final_status
            run.finished_at = self._clock()
            self._active_run_id = None

    def _run_job_to_status(self) -> RunStatus:
        """Run the job and return how it ended.

        The run's thread is a top level of the program, so every error
        ends here: it is logged into the run's log, not raised.

        Returns:
            :attr:`RunStatus.SUCCEEDED` or :attr:`RunStatus.FAILED`.
        """
        try:
            self._run_job()
        except SourceUnavailableError as error:
            _logger.error("ETL run failed: %s", error)
            return RunStatus.FAILED
        except Exception:
            _logger.exception("ETL run failed")
            return RunStatus.FAILED
        return RunStatus.SUCCEEDED

    def _forget_oldest_finished_runs(self) -> None:
        """Drop the oldest finished runs beyond the kept number."""
        finished_run_ids = [
            run_id
            for run_id, run in self._runs.items()
            if run.status is not RunStatus.RUNNING
        ]
        excess_count = len(self._runs) - self._max_kept_runs
        for run_id in finished_run_ids[: max(excess_count, 0)]:
            del self._runs[run_id]
