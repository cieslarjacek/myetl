"""World Bank indicators: annual GDP per capita and population.

Both indicators are read together, so GDP per capita can be derived
from GDP and population of the same country and year. Total GDP is
not an output column and is dropped afterwards.
"""

__all__ = ["GDP_PER_CAPITA_COLUMN", "PIPELINES"]

from types import MappingProxyType
from typing import Final

from myetl import scope
from myetl.pipelines.source_pipeline import SourcePipeline
from myetl.sources import worldbank
from myetl.transform.readers import JsonRecordReader
from myetl.transform.steps import (
    CountryFilter,
    ObservationBuilder,
    PeriodParser,
    Ratio,
    SourceColumns,
    VariableDeriver,
    VariablesSelector,
    YearFilter,
)

#: Output column: GDP (PPP, constant 2021 international $) per person.
GDP_PER_CAPITA_COLUMN: Final[str] = "gdp_per_capita_ppp_const2021_intl_usd"

#: Record fields, read as columns of the same name.
_RECORD_COLUMNS: Final = SourceColumns(
    worldbank.RecordField.COUNTRY,
    worldbank.RecordField.DATE,
    worldbank.RecordField.INDICATOR,
    worldbank.RecordField.VALUE,
)

#: The World Bank pipeline.
PIPELINES: Final[tuple[SourcePipeline, ...]] = (
    SourcePipeline(
        resource_codes=tuple(
            indicator.code for indicator in worldbank.PIPELINE_INDICATORS
        ),
        reader=JsonRecordReader(
            MappingProxyType(
                {
                    record_field: str(record_field)
                    for record_field in worldbank.RecordField
                }
            )
        ),
        steps=(
            ObservationBuilder(_RECORD_COLUMNS),
            PeriodParser(),
            CountryFilter(scope.ISO3_BY_ISO3),
            YearFilter(scope.DEFAULT_FIRST_YEAR),
            VariablesSelector(
                MappingProxyType(
                    {
                        indicator.code: indicator.target_column
                        for indicator in worldbank.PIPELINE_INDICATORS
                    }
                )
            ),
            VariableDeriver(
                GDP_PER_CAPITA_COLUMN,
                Ratio(
                    worldbank.GDP_PPP.target_column,
                    worldbank.POPULATION.target_column,
                ),
            ),
            VariablesSelector(
                MappingProxyType(
                    {
                        GDP_PER_CAPITA_COLUMN: GDP_PER_CAPITA_COLUMN,
                        worldbank.POPULATION.target_column: (
                            worldbank.POPULATION.target_column
                        ),
                    }
                )
            ),
        ),
    ),
)
