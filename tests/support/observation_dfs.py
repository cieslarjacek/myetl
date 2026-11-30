"""Observation data frames for the transformer and pipeline tests.

On the test path (``pythonpath`` and ``mypy_path`` in
``pyproject.toml``), like ``scripts/`` for the fixture recorder.
"""

__all__ = [
    "ALL_MONTHS",
    "COMPARED_DECIMALS",
    "OBSERVATION_HEADER",
    "ObservationRow",
    "YearMonths",
    "annual_values",
    "monthly_rows",
    "observation_df",
    "observation_rows",
]

from collections.abc import Iterable
from dataclasses import dataclass

import pandas as pd

type ObservationRow = tuple[str, int, int, str, float]

OBSERVATION_HEADER = ["country", "year", "sub_period", "variable", "value"]


#: Decimals kept when comparing values, so that float noise such as
#: 0.18000000000000002 compares equal to 0.18.
COMPARED_DECIMALS = 9


def observation_df(
    rows: Iterable[ObservationRow], header: list[str] = OBSERVATION_HEADER
) -> pd.DataFrame:
    """Build an observation data frame from observation rows."""
    return pd.DataFrame(list(rows), columns=header)


def observation_rows(
    df: pd.DataFrame,
    header: list[str] = OBSERVATION_HEADER,
    compared_decimals: int = COMPARED_DECIMALS,
) -> list[ObservationRow]:
    """Return the rows of an observation data frame, sorted."""
    return sorted(
        (
            str(country),
            int(year),
            int(sub_period),
            str(variable),
            round(float(value), compared_decimals),
        )
        for country, year, sub_period, variable, value in df.loc[
            :, header
        ].itertuples(index=False, name=None)
    )


@dataclass(frozen=True, slots=True)
class YearMonths:
    """Months of one year, e.g. the months a variable has a value."""

    year: int
    months: Iterable[int]


def monthly_rows(
    country: str, variable: str, year_months: YearMonths
) -> list[ObservationRow]:
    """Return one observation of 1.0 per month."""
    return [
        (country, year_months.year, month, variable, 1.0)
        for month in year_months.months
    ]


def annual_values(
    df: pd.DataFrame, header: list[str] = OBSERVATION_HEADER
) -> dict[tuple[str, int, str], float]:
    """Return ``(country, year, variable) -> value`` of annual rows."""
    return {
        (str(country), int(year), str(variable)): float(value)
        for country, year, _sub_period, variable, value in df.loc[
            :, header
        ].itertuples(index=False, name=None)
    }


ALL_MONTHS = range(1, 13)
