"""Eurostat datasets: annual renewable shares, prices and generation.

Every dataset is read the same way into observations of the countries
in scope; then each gets its own steps:

1. ``nrg_ind_ren``, annual: as published.
2. ``nrg_pc_204``, half-yearly: gaps reported, then the mean of both
   halves.
3. ``nrg_cb_pem``, monthly: fossil generation derived as
   ``CF - CF_R`` per month, implausible months left out, gaps
   reported, then the sum of 12 months, converted from GWh to TWh.
"""

__all__ = [
    "FOSSIL_GENERATION_COLUMN",
    "HALF_YEARS_PER_YEAR",
    "MONTHS_PER_YEAR",
    "PIPELINES",
    "TWH_PER_GWH",
]

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from myetl import scope
from myetl.pipelines.source_pipeline import SourcePipeline
from myetl.sources import eurostat
from myetl.transform.readers import CsvReader
from myetl.transform.steps import (
    Aggregation,
    ColumnRenamer,
    CountryFilter,
    DfStep,
    Difference,
    GapReporter,
    ImplausibleValueRemover,
    NonNegativeRule,
    ObservationBuilder,
    PartOfWholeRule,
    PeriodParser,
    SourceColumns,
    ValueExtractor,
    VariableDeriver,
    VariableScaler,
    VariablesSelector,
    YearAggregator,
    YearFilter,
)

HALF_YEARS_PER_YEAR: Final[int] = 2
MONTHS_PER_YEAR: Final[int] = 12

#: Converts GWh to TWh.
TWH_PER_GWH: Final[float] = 0.001

#: Output column of fossil generation, in TWh.
FOSSIL_GENERATION_COLUMN: Final[str] = "fossil_generation_eurostat_twh"

#: Fossil generation while it is monthly and in GWh. Not a Eurostat
#: code: derived as combustible minus renewable combustible fuels.
_FOSSIL_VARIABLE: Final[str] = "FOSSIL"

#: Generation variables that are summed, converted and output.
_GENERATION_VARIABLES: Final[tuple[str, ...]] = (
    *eurostat.MONTHLY_GENERATION.variables.output_columns,
    _FOSSIL_VARIABLE,
)


def _build_observation_steps(
    dataset: eurostat.Dataset,
    country_keys: Mapping[str, str] = scope.ISO3_BY_EUROSTAT_NAME,
    columns: type[eurostat.Column] = eurostat.Column,
) -> tuple[DfStep, ...]:
    """Return the steps from a dataset's CSV to observations in scope.

    Column names and variables become codes, countries their labels;
    the countries in scope are kept under their ISO3 code.

    Args:
        dataset: The dataset read.
        country_keys: Eurostat label -> ISO3 code.
        columns: Codes of the columns every dataset has.

    Returns:
        The steps, in order.
    """
    return (
        ColumnRenamer(eurostat.get_value_code),
        ValueExtractor(
            (dataset.variables.source_column,), eurostat.get_value_code
        ),
        ValueExtractor((columns.GEO,), eurostat.get_value_label),
        ObservationBuilder(
            SourceColumns(
                columns.GEO,
                columns.PERIOD,
                dataset.variables.source_column,
                columns.VALUE,
            )
        ),
        PeriodParser(),
        CountryFilter(country_keys),
    )


_RES_SHARE_PIPELINE: Final = SourcePipeline(
    resource_codes=(eurostat.RES_SHARE.code,),
    reader=CsvReader(),
    steps=(
        *_build_observation_steps(eurostat.RES_SHARE),
        YearFilter(scope.FIRST_YEAR),
        VariablesSelector(eurostat.RES_SHARE.variables.output_columns),
    ),
)

_HOUSEHOLD_PRICE_PIPELINE: Final = SourcePipeline(
    resource_codes=(eurostat.HOUSEHOLD_PRICE.code,),
    reader=CsvReader(),
    steps=(
        *_build_observation_steps(eurostat.HOUSEHOLD_PRICE),
        GapReporter(HALF_YEARS_PER_YEAR, eurostat.HOUSEHOLD_PRICE.code),
        YearAggregator(HALF_YEARS_PER_YEAR, Aggregation.MEAN),
        YearFilter(scope.FIRST_YEAR),
        VariablesSelector(eurostat.HOUSEHOLD_PRICE.variables.output_columns),
    ),
)

_MONTHLY_GENERATION_PIPELINE: Final = SourcePipeline(
    resource_codes=(eurostat.MONTHLY_GENERATION.code,),
    reader=CsvReader(),
    steps=(
        *_build_observation_steps(eurostat.MONTHLY_GENERATION),
        VariableDeriver(
            _FOSSIL_VARIABLE,
            Difference(
                eurostat.EnergyProduct.COMBUSTIBLE_FUELS,
                eurostat.EnergyProduct.RENEWABLE_COMBUSTIBLE_FUELS,
            ),
        ),
        ImplausibleValueRemover(
            (
                NonNegativeRule(eurostat.EnergyProduct.TOTAL),
                NonNegativeRule(eurostat.EnergyProduct.RENEWABLES),
                NonNegativeRule(_FOSSIL_VARIABLE),
                PartOfWholeRule(
                    eurostat.EnergyProduct.RENEWABLES,
                    eurostat.EnergyProduct.TOTAL,
                ),
                PartOfWholeRule(
                    _FOSSIL_VARIABLE, eurostat.EnergyProduct.TOTAL
                ),
            ),
            eurostat.MONTHLY_GENERATION.code,
        ),
        GapReporter(MONTHS_PER_YEAR, eurostat.MONTHLY_GENERATION.code),
        YearAggregator(MONTHS_PER_YEAR, Aggregation.SUM),
        VariableScaler(_GENERATION_VARIABLES, TWH_PER_GWH),
        YearFilter(scope.FIRST_YEAR),
        VariablesSelector(
            MappingProxyType(
                {
                    **eurostat.MONTHLY_GENERATION.variables.output_columns,
                    _FOSSIL_VARIABLE: FOSSIL_GENERATION_COLUMN,
                }
            )
        ),
    ),
)

#: The Eurostat pipelines, one per dataset in
#: :data:`myetl.sources.eurostat.PIPELINE_DATASETS` order.
PIPELINES: Final[tuple[SourcePipeline, ...]] = (
    _RES_SHARE_PIPELINE,
    _HOUSEHOLD_PRICE_PIPELINE,
    _MONTHLY_GENERATION_PIPELINE,
)
