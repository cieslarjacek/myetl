"""Eurostat: SDMX 3.0 dissemination API.

Responses are SDMX-CSV 2.0 in long format, one row per observation.
With ``labels=both`` every coded value and every coded column name
reads ``"CODE: Label"`` (for example ``"EL: Greece"`` and
``"TIME_PERIOD: Time"``). No ``geo`` filter is sent, so responses
include every country and aggregate (EU27, euro area, ...).
"""

__all__ = [
    "API_BASE_URL",
    "DATAFLOW_VERSION",
    "FORMAT_PARAMS",
    "HOUSEHOLD_PRICE",
    "LABEL_SEPARATOR",
    "MONTHLY_GENERATION",
    "PIPELINE_DATASETS",
    "REQUEST_URL_SETTINGS",
    "REQUIRED_COLUMNS",
    "RES_SHARE",
    "SOURCE_NAME",
    "URL_SAFE_CHARACTERS",
    "Column",
    "Dataset",
    "DimensionFilter",
    "EndpointSettings",
    "EnergyProduct",
    "Period",
    "PeriodRange",
    "QuerySettings",
    "RequestUrlSettings",
    "VariableCodes",
    "fetch_datasets",
    "get_value_code",
    "get_value_label",
]

import enum
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final
from urllib.parse import urlencode

from myetl._docstrings import share_docstring
from myetl.http_client import Fetcher
from myetl.sources.response_validation import (
    SourceResponse,
    read_csv_header,
    validate_columns,
)

#: The source's name: its snapshot file, its cache lock and its
#: pipelines are keyed by it.
SOURCE_NAME: Final[str] = "eurostat"

#: SDMX 3.0 data endpoint for Eurostat dataflows.
API_BASE_URL: Final[str] = (
    "https://ec.europa.eu/eurostat/api/dissemination/sdmx/3.0/data/"
    "dataflow/ESTAT"
)

#: Version of every dataflow: Eurostat keeps the dataflows of its
#: statistical datasets at 1.0 (API FAQ).
DATAFLOW_VERSION: Final[str] = "1.0"

#: Response format: SDMX-CSV 2.0, uncompressed, coded values labelled.
FORMAT_PARAMS: Final[tuple[tuple[str, str], ...]] = (
    ("format", "csvdata"),
    ("formatVersion", "2.0"),
    ("labels", "both"),
    ("compress", "false"),
)

#: Characters kept unescaped in the query, for readable URLs.
URL_SAFE_CHARACTERS: Final[str] = "[],:"

#: Separates the code from the label in a coded value.
LABEL_SEPARATOR: Final[str] = ": "


class Column(enum.StrEnum):
    """Codes of the SDMX-CSV columns every dataset has."""

    #: Country or aggregate.
    GEO = "geo"
    #: Period, e.g. ``"2008-S1"``.
    PERIOD = "TIME_PERIOD"
    #: Value, as text.
    VALUE = "OBS_VALUE"


#: Codes of the SDMX-CSV columns the project reads. Header names are
#: labelled too (``"TIME_PERIOD: Time"``), so match them by code.
REQUIRED_COLUMNS: Final[tuple[str, ...]] = tuple(Column)

#: A period in a dataset's frequency (``"2008"``, ``"2008-S1"`` or
#: ``"2008-01"``). ``None`` leaves that end of a range open.
type Period = str | None

#: Inclusive ``(since, until)`` periods.
type PeriodRange = tuple[Period, Period]


@dataclass(frozen=True, slots=True)
class EndpointSettings:
    """Path of request URLs: ``<base_url>/<DATASET>/<version>``.

    Attributes:
        base_url: Data endpoint.
        dataflow_version: Version of every dataflow requested.
    """

    base_url: str = API_BASE_URL
    dataflow_version: str = DATAFLOW_VERSION


@dataclass(frozen=True, slots=True)
class QuerySettings:
    """Query of request URLs, apart from the dimension filters.

    Attributes:
        format_params: Query parameters that select the response
            format.
        safe_characters: Characters kept unescaped in the query.
    """

    format_params: tuple[tuple[str, str], ...] = FORMAT_PARAMS
    safe_characters: str = URL_SAFE_CHARACTERS


@dataclass(frozen=True, slots=True)
class RequestUrlSettings:
    """How request URLs are built.

    The defaults are the module constants, so the pipeline uses
    :data:`REQUEST_URL_SETTINGS`. Other values are for tests.

    Attributes:
        endpoint: Path of the URL.
        query: Query of the URL.
    """

    endpoint: EndpointSettings = EndpointSettings()
    query: QuerySettings = QuerySettings()


#: Request URL settings used by the pipeline.
REQUEST_URL_SETTINGS: Final[RequestUrlSettings] = RequestUrlSettings()


def get_value_code(
    coded_value: str, *, separator: str = LABEL_SEPARATOR
) -> str:
    """Return the code or label part of a coded value or column name.

    ``get_value_code`` returns the part before the separator,
    ``get_value_label`` the part after it.

    Args:
        coded_value: A value or header name as returned with
            ``labels=both``. E.g. ``"AT: Austria"`` or
            ``"TIME_PERIOD: Time"``.
        separator: Separates the code from the label. Must match
            the ``labels`` setting of the request.

    Returns:
        The code (``"TIME_PERIOD: Time"`` gives ``"TIME_PERIOD"``) or
        the label (``"EL: Greece"`` gives ``"Greece"``). For a value
        without a separator the code is the whole value and the label
        is an empty string.
    """
    return coded_value.partition(separator)[0]


@share_docstring(get_value_code)
def get_value_label(  # noqa: D103 (docstring shared from get_value_code)
    coded_value: str, *, separator: str = LABEL_SEPARATOR
) -> str:
    return coded_value.partition(separator)[2]


@dataclass(frozen=True, slots=True)
class DimensionFilter:
    """A filter on one dimension of a dataset.

    Several values are combined with OR.

    Attributes:
        dimension: Dimension code, e.g. ``FREQ``.
        values: Accepted codes, e.g. ``("A",)``.
    """

    dimension: str
    values: tuple[str, ...]

    def as_query_param(self) -> tuple[str, str]:
        """Return the filter as an SDMX ``c[...]`` query parameter."""
        return f"c[{self.dimension}]", ",".join(self.values)


@dataclass(frozen=True, slots=True)
class VariableCodes:
    """Where a dataset's variables are and which become output columns.

    Attributes:
        source_column: Code of the column whose values tell the
            variables apart, e.g. ``currency`` (``EUR``, ``PPS``).
        output_columns: Variable code -> output column, for the codes
            that become output columns as they are.
    """

    source_column: str
    output_columns: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class Dataset:
    """A Eurostat dataflow with this project's fixed filters.

    Attributes:
        code: Dataset code, e.g. ``nrg_ind_ren``.
        filters: Fixed dimension filters.
        variables: Where the variables are, and their output columns.
    """

    code: str
    filters: tuple[DimensionFilter, ...]
    variables: VariableCodes

    def create_request_url(
        self,
        period_range: PeriodRange | None = None,
        request_settings: RequestUrlSettings = REQUEST_URL_SETTINGS,
    ) -> str:
        """Build the request URL, optionally limited to a time range.

        The pipeline requests the full time range. The limits exist for
        recording small test fixtures.

        Args:
            period_range: First and last period (inclusive), or
                ``None`` for the full time range.
            request_settings: How the URL is built.

        Returns:
            Absolute URL for the SDMX-CSV 2.0 response.
        """
        filters = [*self.filters, *_create_time_filter(period_range)]
        query_params = [
            *request_settings.query.format_params,
            *(
                dimension_filter.as_query_param()
                for dimension_filter in filters
            ),
        ]
        endpoint = request_settings.endpoint
        query = urlencode(
            query_params, safe=request_settings.query.safe_characters
        )
        dataflow_path = f"{self.code.upper()}/{endpoint.dataflow_version}"

        return f"{endpoint.base_url}/{dataflow_path}?{query}"

    def fetch_csv(
        self, url_fetcher: Fetcher, period_range: PeriodRange | None = None
    ) -> SourceResponse:
        """Download the dataset, failing if it is not as expected.

        Args:
            url_fetcher: A callable that downloads a URL.
            period_range: First and last period (inclusive), or
                ``None`` for the full time range.

        Returns:
            The SDMX-CSV response, byte for byte, with the dataset code
            as its resource code.

        Raises:
            ResponseFormatError: If the CSV has no data rows or lacks a
                column in :data:`REQUIRED_COLUMNS`, matched by code.
        """
        url = self.create_request_url(period_range)
        response = SourceResponse(self.code, url, url_fetcher(url))
        csv_header = read_csv_header(response)
        column_codes = [
            get_value_code(column_name) for column_name in csv_header
        ]

        validate_columns(response, column_codes, REQUIRED_COLUMNS)

        return response


def _create_time_filter(
    period_range: PeriodRange | None,
) -> tuple[DimensionFilter, ...]:
    """Return the ``TIME_PERIOD`` filter for a range, if it has bounds.

    Args:
        period_range: First and last period (inclusive) or ``None``
            for no range.

    Returns:
        One filter or none when there is no bound at all.
    """
    since, until = period_range or (None, None)
    bounds = [
        f"{operator}:{period}"
        for operator, period in (("ge", since), ("le", until))
        if period is not None
    ]
    if not bounds:
        return ()
    # "+" combines conditions with AND. urlencode sends it as %2B, which
    # the server decodes back to "+" (a bare "+" would mean a space).
    return (DimensionFilter("TIME_PERIOD", ("+".join(bounds),)),)


#: Share of renewable energy (%), annual: overall (``REN``) and in
#: electricity (``REN_ELC``). Published from 2004.
RES_SHARE: Final[Dataset] = Dataset(
    code="nrg_ind_ren",
    filters=(
        DimensionFilter("FREQ", ("A",)),
        DimensionFilter("UNIT", ("PC",)),
        DimensionFilter("NRG_BAL", ("REN", "REN_ELC")),
    ),
    variables=VariableCodes(
        source_column="nrg_bal",
        output_columns=MappingProxyType(
            {
                "REN": "res_share_overall_pct",
                "REN_ELC": "res_share_electricity_pct",
            }
        ),
    ),
)

#: Household electricity price per kWh, semi-annual: band DC
#: (2 500-4 999 kWh/year), all taxes and levies, in EUR and PPS.
#: Published from 2007-S1 with the current bands.
HOUSEHOLD_PRICE: Final[Dataset] = Dataset(
    code="nrg_pc_204",
    filters=(
        DimensionFilter("FREQ", ("S",)),
        DimensionFilter("SIEC", ("E7000",)),
        DimensionFilter("UNIT", ("KWH",)),
        DimensionFilter("NRG_CONS", ("KWH2500-4999",)),
        DimensionFilter("TAX", ("I_TAX",)),
        DimensionFilter("CURRENCY", ("EUR", "PPS")),
    ),
    variables=VariableCodes(
        source_column="currency",
        output_columns=MappingProxyType(
            {
                "EUR": "household_price_eur_per_kwh",
                "PPS": "household_price_pps_per_kwh",
            }
        ),
    ),
)


class EnergyProduct(enum.StrEnum):
    """SIEC codes of the monthly generation.

    SIEC is Eurostat's Standard International Energy Product
    Classification.
    """

    #: All fuels.
    TOTAL = "TOTAL"
    #: Renewables and biofuels.
    RENEWABLES = "RA000"
    #: Combustible fuels, fossil and renewable.
    COMBUSTIBLE_FUELS = "CF"
    #: Renewable combustible fuels, e.g. biomass.
    RENEWABLE_COMBUSTIBLE_FUELS = "CF_R"


#: Net electricity generation (GWh), monthly; summed to years and
#: converted to TWh downstream. Fossil generation, derived from ``CF``
#: and ``CF_R``, gets its output column in the pipeline.
#:
#: * ``TOTAL``: all fuels, from 2008-01 (Croatia from 2011-01).
#: * ``RA000``: renewables and biofuels, from 2017-01.
#: * ``CF`` and ``CF_R``: combustible fuels, all and renewable only.
#:   Fossil generation is derived as ``CF - CF_R``, from 2017-01. It
#:   matches Eurostat's fossil energy (``FE``), which is published only
#:   from 2023/2024, and includes peat, oil shale and non-renewable
#:   waste.
MONTHLY_GENERATION: Final[Dataset] = Dataset(
    code="nrg_cb_pem",
    filters=(
        DimensionFilter("FREQ", ("M",)),
        DimensionFilter("SIEC", tuple(EnergyProduct)),
        DimensionFilter("UNIT", ("GWH",)),
    ),
    variables=VariableCodes(
        source_column="siec",
        output_columns=MappingProxyType(
            {
                EnergyProduct.TOTAL: "net_generation_eurostat_twh",
                EnergyProduct.RENEWABLES: (
                    "renewables_generation_eurostat_twh"
                ),
            }
        ),
    ),
)

#: Every dataset the pipeline requests.
PIPELINE_DATASETS: Final[tuple[Dataset, ...]] = (
    RES_SHARE,
    HOUSEHOLD_PRICE,
    MONTHLY_GENERATION,
)


def fetch_datasets(
    url_fetcher: Fetcher, datasets: Iterable[Dataset]
) -> tuple[SourceResponse, ...]:
    """Download each dataset over its full time range.

    Args:
        url_fetcher: A callable that downloads a URL.
        datasets: Datasets to download, e.g.
            :data:`PIPELINE_DATASETS`.

    Returns:
        One response per dataset, in the order of ``datasets``.

    Raises:
        ResponseFormatError: If a dataset response is not as expected.
    """
    return tuple(dataset.fetch_csv(url_fetcher) for dataset in datasets)
