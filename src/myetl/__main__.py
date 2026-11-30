"""Command line: ``python -m myetl`` runs the ETL once.

The snapshot cache and output directories come from
``MYETL_CACHE_DIR`` and ``MYETL_OUTPUT_DIR``; ``--output-dir``
overrides the latter. Progress is logged to the console.
"""

__all__ = ["LOG_FORMAT", "ExitCode", "main"]

import argparse
import enum
import logging
import os
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import replace
from pathlib import Path
from typing import Final

from myetl.etl import EtlSettings, run_etl
from myetl.extract import SourceUnavailableError
from myetl.http_client import Fetcher, HttpFetcher

#: Console log format: time, level, logger and message.
LOG_FORMAT: Final[str] = "%(asctime)s %(levelname)s %(name)s: %(message)s"

#: The package logger, the parent of every ``myetl`` logger.
_logger = logging.getLogger(__package__)


class ExitCode(enum.IntEnum):
    """Process exit status of the command."""

    SUCCESS = 0
    FAILURE = 1


def main(
    argv: Sequence[str] | None = None,
    environment: Mapping[str, str] = os.environ,
    fetcher_factory: Callable[
        [], AbstractContextManager[Fetcher]
    ] = HttpFetcher,
) -> ExitCode:
    """Run the ETL once and return the exit status.

    This is the top level of the program, so any error ends here: it
    is logged and turned into :attr:`ExitCode.FAILURE`.

    Args:
        argv: Command-line arguments, without the program name;
            ``None`` reads them from ``sys.argv``.
        environment: Environment variables.
        fetcher_factory: Opens the URL fetcher for the run.

    Returns:
        :attr:`ExitCode.SUCCESS` if the CSV was written.
    """
    settings = _parse_settings(argv, environment)

    try:
        with fetcher_factory() as url_fetcher:
            run_etl(settings, url_fetcher)
    except SourceUnavailableError as error:
        _logger.error("ETL run failed: %s", error)
        return ExitCode.FAILURE
    except Exception:
        _logger.exception("ETL run failed")
        return ExitCode.FAILURE

    return ExitCode.SUCCESS


def _parse_settings(
    argv: Sequence[str] | None, environment: Mapping[str, str]
) -> EtlSettings:
    """Return the run settings from the environment and the arguments.

    Args:
        argv: Command-line arguments, without the program name.
        environment: Environment variables.

    Returns:
        Settings from the environment, with ``--output-dir`` applied.
    """
    parser = argparse.ArgumentParser(
        prog="python -m myetl", description="Run the myetl ETL once."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="directory of the output CSV (default: 'data/output' "
        "or environment variable MYETL_OUTPUT_DIR if set)",
    )
    arguments = parser.parse_args(argv)
    settings = EtlSettings.from_environment(environment)
    output_directory: Path | None = arguments.output_dir

    if output_directory is None:
        return settings
    return replace(settings, output_directory=output_directory)


def _configure_logging(log_format: str = LOG_FORMAT) -> None:
    """Log INFO and above to the console."""
    logging.basicConfig(level=logging.INFO, format=log_format)


if __name__ == "__main__":
    _configure_logging()
    raise SystemExit(main())
