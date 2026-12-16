"""Our World in Data (OWID): energy dataset.

The whole CSV is downloaded: one row per country or region and year,
from 1900, about 130 columns. Regions have an empty ``iso_code``.
"""

__all__ = [
    "COLUMNS",
    "ENERGY_CSV_URL",
    "KEY_COLUMNS",
    "REQUIRED_COLUMNS",
    "RESOURCE_CODE",
    "SOURCE_NAME",
    "Column",
    "fetch_energy_csv",
]

import enum
from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from myetl.http_client import Fetcher
from myetl.sources.response_validation import (
    SourceResponse,
    read_csv_header,
    validate_columns,
)

#: The source's name: its snapshot file, its cache lock and its
#: pipelines are keyed by it.
SOURCE_NAME: Final[str] = "owid"

#: Full energy dataset (about 9 MB), from its GitHub repository.
ENERGY_CSV_URL: Final[str] = (
    "https://raw.githubusercontent.com/owid/energy-data/master/"
    "owid-energy-data.csv"
)

#: Identifies the energy CSV among cached responses (OWID's file name).
RESOURCE_CODE: Final[str] = "owid-energy-data"


class Column(enum.StrEnum):
    """Columns that identify a row."""

    #: Country or region name.
    COUNTRY = "country"
    #: Calendar year.
    YEAR = "year"
    #: ISO 3166-1 alpha-3 code; empty for regions.
    ISO_CODE = "iso_code"


#: Columns that identify a row.
KEY_COLUMNS: Final[tuple[str, ...]] = tuple(Column)

#: OWID column -> output column. Electricity values since 2000 are
#: Ember's yearly electricity data, republished by OWID.
COLUMNS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "electricity_generation": "electricity_generation_twh",
        "renewables_electricity": "renewables_electricity_twh",
        "fossil_electricity": "fossil_electricity_twh",
        "nuclear_electricity": "nuclear_electricity_twh",
        "wind_electricity": "wind_electricity_twh",
        "solar_electricity": "solar_electricity_twh",
        "hydro_electricity": "hydro_electricity_twh",
        "renewables_share_elec": "renewables_share_elec_pct",
        "fossil_share_elec": "fossil_share_elec_pct",
        "carbon_intensity_elec": "carbon_intensity_elec_gco2e_per_kwh",
    }
)

#: Every column the project reads from the CSV.
REQUIRED_COLUMNS: Final[tuple[str, ...]] = (*KEY_COLUMNS, *COLUMNS)


def fetch_energy_csv(url_fetcher: Fetcher) -> SourceResponse:
    """Download the energy CSV, failing if it is not as expected.

    Args:
        url_fetcher: A callable that downloads a URL.

    Returns:
        The whole CSV, byte for byte, with :data:`RESOURCE_CODE` as its
        resource code.

    Raises:
        ResponseFormatError: If the CSV has no data rows or lacks a
            column in :data:`REQUIRED_COLUMNS`.
    """
    response = SourceResponse(
        RESOURCE_CODE, ENERGY_CSV_URL, url_fetcher(ENERGY_CSV_URL)
    )
    csv_header = read_csv_header(response)
    validate_columns(response, csv_header, REQUIRED_COLUMNS)

    return response
