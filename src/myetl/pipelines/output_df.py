"""Output data frame: every source's observations, one row per year.

1. :func:`run_source_pipelines` runs each source's pipelines on its
   snapshot and stacks their annual observations.
2. :func:`build_output_df` derives electricity generation per
   capita, puts every variable on the grid of countries in scope by
   years, adds the key columns and rounds each column.
3. :func:`format_csv` writes the data frame as CSV.

The grid runs from :data:`myetl.scope.FIRST_YEAR` to the latest year
in which any source has an annual value. A missing value stays empty;
nothing is filled in.
"""

__all__ = [
    "DERIVED_STEPS",
    "ELECTRICITY_PER_CAPITA_COLUMN",
    "MWH_PER_TWH",
    "OUTPUT_COLUMNS",
    "OUTPUT_ENCODING",
    "SOURCE_PIPELINES",
    "KeyColumn",
    "MissingSnapshotError",
    "NoObservationsError",
    "OutputColumn",
    "build_output_df",
    "format_csv",
    "run_source_pipelines",
    "transform_snapshots",
]

import enum
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

import pandas as pd

from myetl import scope
from myetl.extract import Snapshot
from myetl.pipelines import eurostat, owid, worldbank
from myetl.pipelines.source_pipeline import SourcePipeline
from myetl.sources import eurostat as eurostat_source
from myetl.sources import owid as owid_source
from myetl.sources import worldbank as worldbank_source
from myetl.transform.observations import (
    OBSERVATION_COLUMNS,
    ObservationColumns,
)
from myetl.transform.steps import DfStep, Ratio, VariableDeriver

#: Converts TWh per person to MWh per person.
MWH_PER_TWH: Final[float] = 1_000_000.0

#: Output column: electricity generation per person, in MWh.
ELECTRICITY_PER_CAPITA_COLUMN: Final[str] = (
    "electricity_generation_per_capita_mwh"
)

#: Encoding of the output CSV.
OUTPUT_ENCODING: Final[str] = "utf-8"

#: Pipelines of each source, by the source name of its snapshot.
SOURCE_PIPELINES: Final[Mapping[str, tuple[SourcePipeline, ...]]] = (
    MappingProxyType(
        {
            owid_source.SOURCE_NAME: owid.PIPELINES,
            eurostat_source.SOURCE_NAME: eurostat.PIPELINES,
            worldbank_source.SOURCE_NAME: worldbank.PIPELINES,
        }
    )
)


class KeyColumn(enum.StrEnum):
    """Columns that identify a row of the output data frame."""

    #: ISO 3166-1 alpha-3 code.
    COUNTRY_ISO3 = "country_iso3"
    #: English short name, from the country table.
    COUNTRY_NAME = "country_name"
    #: Calendar year.
    YEAR = "year"


class MissingSnapshotError(LookupError):
    """A source with pipelines has no snapshot.

    Attributes:
        source_names: Sources without a snapshot.
    """

    def __init__(self, source_names: tuple[str, ...]) -> None:
        """Keep the names of the sources without a snapshot.

        Args:
            source_names: Sources without a snapshot.
        """
        super().__init__(source_names)
        self.source_names = source_names

    def __str__(self) -> str:
        """Return the message naming the sources."""
        return f"no snapshot for sources {list(self.source_names)}"


class NoObservationsError(ValueError):
    """No source has an annual value, so the grid has no year.

    Attributes:
        first_year: First year of the grid.
    """

    def __init__(self, first_year: int) -> None:
        """Keep the first year of the grid.

        Args:
            first_year: First year of the grid.
        """
        super().__init__(first_year)
        self.first_year = first_year

    def __str__(self) -> str:
        """Return the message naming the first year."""
        return f"no source has an annual value from {self.first_year} on"


@dataclass(frozen=True, slots=True)
class OutputColumn:
    """A value column of the output data frame.

    Attributes:
        name: Column name, as the source pipelines name the variable.
        decimals: Decimals kept; 0 writes the column as integers.

    Raises:
        ValueError: If ``decimals`` is negative.
    """

    name: str
    decimals: int

    def __post_init__(self) -> None:
        """Reject a negative number of decimals."""
        if self.decimals < 0:
            raise ValueError(
                f"{self.name}: decimals must be >= 0, got {self.decimals}"
            )

    @property
    def is_integer(self) -> bool:
        """Whether the column is written as integers."""
        return self.decimals == 0


_OWID_COLUMNS: Final = owid_source.COLUMNS
_RES_SHARE_COLUMNS: Final = eurostat_source.RES_SHARE.variables.output_columns
_PRICE_COLUMNS: Final = (
    eurostat_source.HOUSEHOLD_PRICE.variables.output_columns
)
_GENERATION_COLUMNS: Final = (
    eurostat_source.MONTHLY_GENERATION.variables.output_columns
)
_ENERGY_PRODUCT: Final = eurostat_source.EnergyProduct
_POPULATION_COLUMN: Final[str] = worldbank_source.POPULATION.target_column

#: Value columns of the output data frame, in output order (data
#: contract, section 3), with the decimals each keeps.
OUTPUT_COLUMNS: Final[tuple[OutputColumn, ...]] = (
    OutputColumn(_OWID_COLUMNS["electricity_generation"], decimals=3),
    OutputColumn(_OWID_COLUMNS["renewables_electricity"], decimals=3),
    OutputColumn(_OWID_COLUMNS["fossil_electricity"], decimals=3),
    OutputColumn(_OWID_COLUMNS["nuclear_electricity"], decimals=3),
    OutputColumn(_OWID_COLUMNS["wind_electricity"], decimals=3),
    OutputColumn(_OWID_COLUMNS["solar_electricity"], decimals=3),
    OutputColumn(_OWID_COLUMNS["hydro_electricity"], decimals=3),
    OutputColumn(_OWID_COLUMNS["renewables_share_elec"], decimals=3),
    OutputColumn(_OWID_COLUMNS["fossil_share_elec"], decimals=3),
    OutputColumn(_OWID_COLUMNS["carbon_intensity_elec"], decimals=3),
    OutputColumn(_RES_SHARE_COLUMNS["REN"], decimals=3),
    OutputColumn(_RES_SHARE_COLUMNS["REN_ELC"], decimals=3),
    OutputColumn(_PRICE_COLUMNS["EUR"], decimals=4),
    OutputColumn(_PRICE_COLUMNS["PPS"], decimals=4),
    OutputColumn(_GENERATION_COLUMNS[_ENERGY_PRODUCT.TOTAL], decimals=3),
    OutputColumn(_GENERATION_COLUMNS[_ENERGY_PRODUCT.RENEWABLES], decimals=3),
    OutputColumn(eurostat.FOSSIL_GENERATION_COLUMN, decimals=3),
    OutputColumn(worldbank.GDP_PER_CAPITA_COLUMN, decimals=2),
    OutputColumn(_POPULATION_COLUMN, decimals=0),
    OutputColumn(ELECTRICITY_PER_CAPITA_COLUMN, decimals=3),
    OutputColumn(owid.RENEWABLES_MINUS_FOSSIL_SHARE_COLUMN, decimals=3),
)

#: Variables derived from more than one source, before the pivot.
DERIVED_STEPS: Final[tuple[DfStep, ...]] = (
    VariableDeriver(
        ELECTRICITY_PER_CAPITA_COLUMN,
        Ratio(
            _OWID_COLUMNS["electricity_generation"],
            _POPULATION_COLUMN,
            factor=MWH_PER_TWH,
        ),
    ),
)


@dataclass(frozen=True, slots=True)
class _Grid:
    """Rows of the output data frame: each country in scope by year.

    Attributes:
        iso3_codes: Countries, sorted.
        years: Years, ascending.
    """

    iso3_codes: tuple[str, ...]
    years: range

    def to_index(self, columns: ObservationColumns) -> pd.MultiIndex:
        """Return the grid as a ``(country, year)`` index.

        Args:
            columns: Names of the observation columns.

        Returns:
            One entry per country and year, sorted.
        """
        return pd.MultiIndex.from_product(
            [self.iso3_codes, self.years],
            names=[columns.country, columns.year],
        )


def transform_snapshots(snapshots: Mapping[str, Snapshot]) -> pd.DataFrame:
    """Return the output data frame made from every source's snapshot.

    Args:
        snapshots: Snapshot of each source, by source name.

    Returns:
        The output data frame, as :func:`build_output_df` returns it.

    Raises:
        MissingSnapshotError: If a source has no snapshot.
        NoObservationsError: If no source has an annual value.
    """
    return build_output_df(run_source_pipelines(snapshots))


def run_source_pipelines(
    snapshots: Mapping[str, Snapshot],
    source_pipelines: Mapping[
        str, tuple[SourcePipeline, ...]
    ] = SOURCE_PIPELINES,
) -> pd.DataFrame:
    """Return the annual observations of every source pipeline.

    Args:
        snapshots: Snapshot of each source, by source name.
        source_pipelines: Pipelines of each source, by source name.

    Returns:
        The observations of all pipelines, stacked.

    Raises:
        MissingSnapshotError: If a source has no snapshot.
    """
    _require_snapshots(snapshots, tuple(source_pipelines))
    pipeline_outputs = [
        pipeline.run(snapshots[source_name])
        for source_name, pipelines in source_pipelines.items()
        for pipeline in pipelines
    ]

    return pd.concat(pipeline_outputs, ignore_index=True)


def build_output_df(
    long_df: pd.DataFrame,
    countries: tuple[scope.Country, ...] = scope.COUNTRIES,
    first_year: int = scope.FIRST_YEAR,
    output_columns: tuple[OutputColumn, ...] = OUTPUT_COLUMNS,
    derived_steps: tuple[DfStep, ...] = DERIVED_STEPS,
) -> pd.DataFrame:
    """Return one row per country and year with every output column.

    Args:
        long_df: Annual observations of every source, keyed by ISO3
            code.
        countries: Countries in scope.
        first_year: First year of the grid.
        output_columns: Value columns, in output order.
        derived_steps: Steps deriving variables from several sources.

    Returns:
        Key columns then value columns, sorted by country and year;
        a value no source has is missing.

    Raises:
        NoObservationsError: If no source has an annual value.
    """
    for step in derived_steps:
        long_df = step.apply(long_df)

    grid = _Grid(
        iso3_codes=tuple(sorted(country.iso3 for country in countries)),
        years=_find_grid_years(long_df, first_year),
    )
    variable_names = [column.name for column in output_columns]
    wide_df = _pivot_to_grid(long_df, grid, variable_names)
    name_by_iso3 = {country.iso3: country.name for country in countries}
    output_df = _add_key_columns(wide_df, name_by_iso3)

    return _round_values(output_df, output_columns)


def format_csv(
    output_df: pd.DataFrame, encoding: str = OUTPUT_ENCODING
) -> bytes:
    """Return the output data frame as CSV.

    Comma-separated with a header row, ``.`` as the decimal separator,
    an empty field for a missing value and Unix line endings.

    Args:
        output_df: The output data frame.
        encoding: Text encoding of the CSV.

    Returns:
        The CSV document.
    """
    csv_text = output_df.to_csv(index=False, lineterminator="\n")
    return csv_text.encode(encoding)


def _require_snapshots(
    snapshots: Mapping[str, Snapshot], source_names: Iterable[str]
) -> None:
    """Raise if a source has no snapshot.

    Args:
        snapshots: Snapshot of each source, by source name.
        source_names: Sources that need a snapshot.

    Raises:
        MissingSnapshotError: If a source has no snapshot.
    """
    missing_names = tuple(
        source_name
        for source_name in source_names
        if source_name not in snapshots
    )
    if missing_names:
        raise MissingSnapshotError(missing_names)


def _find_grid_years(
    long_df: pd.DataFrame,
    first_year: int,
    columns: ObservationColumns = OBSERVATION_COLUMNS,
) -> range:
    """Return the years from the first year to the latest with a value.

    Args:
        long_df: Annual observations.
        first_year: First year of the grid.
        columns: Names of the observation columns.

    Returns:
        The grid's years.

    Raises:
        NoObservationsError: If no observation is from the first year
            on.
    """
    observed_years = long_df[columns.year]
    if observed_years.empty or observed_years.max() < first_year:
        raise NoObservationsError(first_year)

    return range(first_year, int(observed_years.max()) + 1)


def _pivot_to_grid(
    long_df: pd.DataFrame,
    grid: _Grid,
    variable_names: list[str],
    columns: ObservationColumns = OBSERVATION_COLUMNS,
) -> pd.DataFrame:
    """Return one row per grid entry and one column per variable.

    Args:
        long_df: Annual observations.
        grid: Countries and years of the rows.
        variable_names: Variables to keep, in column order.
        columns: Names of the observation columns.

    Returns:
        Values indexed by ``(country, year)``; missing where no source
        has a value.
    """
    wide_df = long_df.pivot(
        index=[columns.country, columns.year],
        columns=columns.variable,
        values=columns.value,
    )

    return wide_df.reindex(
        index=grid.to_index(columns), columns=variable_names
    ).rename_axis(columns=None)


def _add_key_columns(
    wide_df: pd.DataFrame,
    name_by_iso3: Mapping[str, str],
    columns: ObservationColumns = OBSERVATION_COLUMNS,
) -> pd.DataFrame:
    """Return the values with the key columns first.

    Args:
        wide_df: Values indexed by ``(country, year)``.
        name_by_iso3: ISO3 code -> country name.
        columns: Names of the observation columns.

    Returns:
        ``country_iso3``, ``country_name`` and ``year``, then the
        values.
    """
    keyed_df = wide_df.reset_index().rename(
        columns={
            columns.country: str(KeyColumn.COUNTRY_ISO3),
            columns.year: str(KeyColumn.YEAR),
        }
    )
    iso3_codes = keyed_df[KeyColumn.COUNTRY_ISO3]
    keyed_df = keyed_df.assign(
        **{str(KeyColumn.COUNTRY_NAME): iso3_codes.map(name_by_iso3)}
    )
    key_names = [str(key_column) for key_column in KeyColumn]
    value_names = list(wide_df.columns)

    return keyed_df.loc[:, [*key_names, *value_names]]


def _round_values(
    output_df: pd.DataFrame, output_columns: tuple[OutputColumn, ...]
) -> pd.DataFrame:
    """Return the data frame with each value column rounded.

    Args:
        output_df: The output data frame.
        output_columns: Value columns with their decimals.

    Returns:
        The data frame with rounded values; columns with no decimals as
        nullable integers.
    """
    rounded_df = output_df.round(
        {column.name: column.decimals for column in output_columns}
    )
    integer_names = [
        column.name for column in output_columns if column.is_integer
    ]

    return rounded_df.astype({name: "Int64" for name in integer_names})
