"""OWID energy dataset: annual electricity generation and shares.

The wide CSV (one column per variable) is melted into observations of
the columns in :data:`myetl.sources.owid.COLUMNS`, under their output
names, plus the difference of the renewable and fossil shares.
"""

__all__ = ["PIPELINES", "RENEWABLES_MINUS_FOSSIL_SHARE_COLUMN"]

from typing import Final

from myetl import scope
from myetl.pipelines.source_pipeline import SourcePipeline
from myetl.sources import owid
from myetl.transform.observations import OBSERVATION_COLUMNS
from myetl.transform.readers import CsvReader
from myetl.transform.steps import (
    ColumnMelter,
    CountryFilter,
    Difference,
    ObservationBuilder,
    PeriodParser,
    SourceColumns,
    VariableDeriver,
    VariablesSelector,
    YearFilter,
)

#: Output column: renewables share minus fossil share of generation, in
#: percentage points.
RENEWABLES_MINUS_FOSSIL_SHARE_COLUMN: Final[str] = (
    "renewables_minus_fossil_share_pp"
)

#: The OWID pipeline.
PIPELINES: Final[tuple[SourcePipeline, ...]] = (
    SourcePipeline(
        resource_codes=(owid.RESOURCE_CODE,),
        reader=CsvReader(),
        steps=(
            ColumnMelter(
                (owid.Column.ISO_CODE, owid.Column.YEAR), tuple(owid.COLUMNS)
            ),
            ObservationBuilder(
                SourceColumns(
                    owid.Column.ISO_CODE,
                    owid.Column.YEAR,
                    OBSERVATION_COLUMNS.variable,
                    OBSERVATION_COLUMNS.value,
                )
            ),
            PeriodParser(),
            CountryFilter(scope.ISO3_BY_ISO3),
            YearFilter(scope.DEFAULT_FIRST_YEAR),
            VariablesSelector(owid.COLUMNS),
            VariableDeriver(
                RENEWABLES_MINUS_FOSSIL_SHARE_COLUMN,
                Difference(
                    owid.COLUMNS["renewables_share_elec"],
                    owid.COLUMNS["fossil_share_elec"],
                ),
            ),
        ),
    ),
)
