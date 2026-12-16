"""Command line: ``python -m myetl`` runs the ETL once.

The snapshot cache and output directories come from
``MYETL_CACHE_DIR`` and ``MYETL_OUTPUT_DIR``; ``--output-dir``
overrides the latter. Progress is logged to the console.
"""

__all__ = ["ExitCode", "main"]

import argparse
import enum
import logging
import os
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path

from myetl.etl import LOG_FORMAT, EtlJob, EtlSettings, FetcherFactory
from myetl.extract import (
    CACHE_DIR_VARIABLE,
    DEFAULT_CACHE_DIR,
    SourceUnavailableError,
)
from myetl.http_client import HttpFetcher
from myetl.load import DEFAULT_OUTPUT_DIR, OUTPUT_DIR_VARIABLE

#: The package logger, the parent of every ``myetl`` logger.
_logger = logging.getLogger(__package__)


class ExitCode(enum.IntEnum):
    """Process exit status of the command."""

    SUCCESS = 0
    FAILURE = 1


def main(
    argv: Sequence[str] | None = None,
    environment: Mapping[str, str] = os.environ,
    fetcher_factory: FetcherFactory = HttpFetcher,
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
        EtlJob(settings, fetcher_factory).run()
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
        prog="python -m myetl",
        description="Run the myetl ETL once.",
        epilog=_describe_environment(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help=(
            f"directory of the output CSV (default: "
            f"'{DEFAULT_OUTPUT_DIR}' or environment variable "
            f"{OUTPUT_DIR_VARIABLE} if set)"
        ),
    )
    arguments = parser.parse_args(argv)
    settings = EtlSettings.from_environment(environment)
    output_dir: Path | None = arguments.output_dir

    if output_dir is None:
        return settings
    return replace(settings, output_dir=output_dir)


def _describe_environment(
    cache_variable: str = CACHE_DIR_VARIABLE,
    default_cache_dir: Path = DEFAULT_CACHE_DIR,
    output_variable: str = OUTPUT_DIR_VARIABLE,
    default_output_dir: Path = DEFAULT_OUTPUT_DIR,
) -> str:
    """Return the help text on environment variables and an example.

    Args:
        cache_variable: Variable that sets the cache directory.
        default_cache_dir: Cache directory when it is unset.
        output_variable: Variable that sets the output directory.
        default_output_dir: Output directory when it is unset.

    Returns:
        The text shown after the options.
    """
    return (
        "environment variables:\n"
        f"  {cache_variable:<18}snapshot cache "
        f"(default: {default_cache_dir})\n"
        f"  {output_variable:<18}output directory "
        f"(default: {default_output_dir})\n"
        "\n"
        "example:\n"
        "  python -m myetl --output-dir /tmp/myetl"
    )


def _configure_logging(log_format: str = LOG_FORMAT) -> None:
    """Log INFO and above to the console."""
    logging.basicConfig(level=logging.INFO, format=log_format)


if __name__ == "__main__":
    _configure_logging()
    raise SystemExit(main())
