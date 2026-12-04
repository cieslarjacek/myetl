"""One ETL run: extract every source, transform, load the CSV.

Progress is logged at INFO level, next to the messages of the steps
themselves (cached or fetched snapshots, gaps, implausible months), so
a caller can show the whole run by listening to the ``myetl`` loggers.
"""

__all__ = [
    "LOG_FORMAT",
    "EtlJob",
    "EtlSettings",
    "FetcherFactory",
    "run_etl",
]

import logging
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Self

from myetl.extract import (
    Clock,
    Extractor,
    SnapshotCache,
    cache_directory_from_environment,
    create_sources,
    utc_now,
)
from myetl.http_client import Fetcher, HttpFetcher
from myetl.load import (
    OUTPUT_FILE_NAME,
    get_output_directory,
    write_file_atomically,
)
from myetl.pipelines.output_df import format_csv, transform_snapshots

#: Log line format of a run: time, level, logger and message.
LOG_FORMAT: Final[str] = "%(asctime)s %(levelname)s %(name)s: %(message)s"

#: Opens a URL fetcher for one run and closes it afterwards.
type FetcherFactory = Callable[[], AbstractContextManager[Fetcher]]

_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class EtlSettings:
    """Where a run keeps snapshots and writes its output.

    Attributes:
        cache_directory: Directory of the snapshot cache.
        output_directory: Directory of the output CSV.
        output_file_name: File name of the output CSV.
    """

    cache_directory: Path
    output_directory: Path
    output_file_name: str = OUTPUT_FILE_NAME

    @classmethod
    def from_environment(cls, environment: Mapping[str, str]) -> Self:
        """Return the settings configured in ``environment``.

        Args:
            environment: Environment variables, e.g. ``os.environ``.

        Returns:
            Settings with the configured or the default directories.
        """
        return cls(
            cache_directory=cache_directory_from_environment(environment),
            output_directory=get_output_directory(environment),
        )

    @property
    def output_path(self) -> Path:
        """Path of the output CSV."""
        return self.output_directory / self.output_file_name


def run_etl(
    settings: EtlSettings, url_fetcher: Fetcher, clock: Clock = utc_now
) -> None:
    """Extract every source, build the output and write it as CSV.

    The CSV is written only after every step succeeded, so a failed
    run leaves the previous CSV as it was.

    Args:
        settings: Where snapshots are kept and the CSV is written.
        url_fetcher: A callable that downloads a URL.
        clock: Returns the current time when called.

    Raises:
        SourceUnavailableError: If a source has no usable snapshot.
    """
    sources = create_sources(clock().year)
    extractor = Extractor(
        SnapshotCache(settings.cache_directory), url_fetcher, clock
    )

    _logger.info("Extracting %d sources", len(sources))
    extract_output = extractor.extract_all(sources)

    _logger.info("Transforming %d snapshots", len(extract_output))
    transform_output = transform_snapshots(extract_output)
    row_count, column_count = transform_output.shape
    _logger.info("Output: %d rows, %d columns", row_count, column_count)

    write_file_atomically(format_csv(transform_output), settings.output_path)
    _logger.info("Wrote %s", settings.output_path)


@dataclass(frozen=True, slots=True)
class EtlJob:
    """One ETL run that opens its own URL fetcher.

    The command line and the API both start runs this way.

    Attributes:
        settings: Where snapshots are kept and the CSV is written.
        fetcher_factory: Opens the URL fetcher for the run.
    """

    settings: EtlSettings
    fetcher_factory: FetcherFactory = HttpFetcher

    def run(self) -> None:
        """Open a URL fetcher and run the ETL with it.

        Raises:
            SourceUnavailableError: If a source has no usable snapshot.
        """
        with self.fetcher_factory() as url_fetcher:
            run_etl(self.settings, url_fetcher)
