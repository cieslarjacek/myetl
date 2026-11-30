"""Unit tests for ``myetl.pipelines.worldbank`` on the recorded fixture.

Expected values were read from ``tests/fixtures/worldbank`` by hand.
"""

import pandas as pd
import pytest
from observation_dfs import annual_values
from recorded_snapshots import load_recorded_snapshot

from myetl import scope
from myetl.pipelines import worldbank


@pytest.fixture(scope="module")
def worldbank_output() -> pd.DataFrame:
    """The World Bank pipeline run on the recorded snapshot."""
    (pipeline,) = worldbank.PIPELINES
    return pipeline.run(load_recorded_snapshot("worldbank"))


def test_output_has_every_country_in_scope_and_no_aggregate(
    worldbank_output: pd.DataFrame,
) -> None:
    assert set(worldbank_output["country"]) == scope.ISO3_BY_ISO3.keys()


def test_total_gdp_is_replaced_by_gdp_per_capita(
    worldbank_output: pd.DataFrame,
) -> None:
    assert set(worldbank_output["variable"]) == {
        worldbank.GDP_PER_CAPITA_COLUMN,
        "population",
    }


def test_gdp_per_capita_is_gdp_divided_by_population(
    worldbank_output: pd.DataFrame,
) -> None:
    values = annual_values(worldbank_output)

    gdp_per_capita = values["GRC", 2008, worldbank.GDP_PER_CAPITA_COLUMN]
    assert gdp_per_capita == pytest.approx(462049965613.57 / 11077841)


def test_population_is_taken_as_published(
    worldbank_output: pd.DataFrame,
) -> None:
    values = annual_values(worldbank_output)

    assert values["GRC", 2008, "population"] == 11077841
