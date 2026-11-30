"""A fake URL fetcher that serves the recorded fixtures.

The pipeline requests full time ranges and large pages, while the
fixtures were recorded as small slices. The fetcher therefore matches a
request by what it asks for (the OWID file, a Eurostat dataset, a World
Bank indicator page), not by its exact URL.
"""

from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from recorded_snapshots import FIXTURE_DIRECTORY

from myetl.sources import eurostat, owid, worldbank


class RecordedFixtureFetcher:
    """Serves recorded fixtures and keeps the URLs it was asked for."""

    def __init__(self, fixture_directory: Path = FIXTURE_DIRECTORY) -> None:
        """Serve the fixtures in ``fixture_directory``."""
        self.fixture_directory = fixture_directory
        self.requested_urls: list[str] = []

    def __call__(self, url: str) -> bytes:
        """Return the fixture of the resource ``url`` asks for."""
        self.requested_urls.append(url)
        return (self.fixture_directory / _find_fixture_path(url)).read_bytes()


def _find_fixture_path(url: str) -> Path:
    """Return the fixture path of a pipeline request URL."""
    if url == owid.ENERGY_CSV_URL:
        return Path("owid") / f"{owid.RESOURCE_CODE}.csv"

    url_parts = urlsplit(url)
    path_segments = url_parts.path.split("/")
    if url.startswith(eurostat.API_BASE_URL):
        dataset_code = path_segments[-2].lower()  # .../<DATASET>/<version>
        return Path("eurostat") / f"{dataset_code}.csv"
    if url.startswith(worldbank.API_BASE_URL):
        indicator_code = path_segments[-1]  # .../indicator/<CODE>
        (page_number,) = parse_qs(url_parts.query)["page"]
        return Path("worldbank") / indicator_code / f"page-{page_number}.json"

    raise KeyError(f"no recorded fixture for {url}")
