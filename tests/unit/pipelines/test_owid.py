"""Unit tests for ``myetl.pipelines.owid`` on the recorded fixture.

Expected values were read from ``tests/fixtures/owid`` by hand.
"""

import pandas as pd
import pytest
from observation_dfs import annual_values
from recorded_snapshots import load_recorded_snapshot

from myetl import scope
from myetl.pipelines import owid
from myetl.sources import owid as owid_source


@pytest.fixture(scope="module")
def owid_output() -> pd.DataFrame:
    """The OWID pipeline run on the recorded snapshot."""
    (pipeline,) = owid.PIPELINES
    return pipeline.run(load_recorded_snapshot("owid"))


def test_output_has_every_country_in_scope_and_no_region(
    owid_output: pd.DataFrame,
) -> None:
    assert set(owid_output["country"]) == scope.ISO3_BY_ISO3.keys()


def test_variables_are_output_columns(owid_output: pd.DataFrame) -> None:
    assert set(owid_output["variable"]) == {
        *owid_source.COLUMNS.values(),
        owid.RENEWABLES_MINUS_FOSSIL_SHARE_COLUMN,
    }


def test_values_are_taken_as_published(owid_output: pd.DataFrame) -> None:
    values = annual_values(owid_output)

    assert values["GRC", 2008, "electricity_generation_twh"] == 62.18
    assert values["GRC", 2009, "wind_electricity_twh"] == 2.54


def test_share_difference_is_renewables_minus_fossil(
    owid_output: pd.DataFrame,
) -> None:
    values = annual_values(owid_output)

    share_difference = values[
        "GRC", 2008, owid.RENEWABLES_MINUS_FOSSIL_SHARE_COLUMN
    ]
    assert share_difference == pytest.approx(9.247 - 90.753)


def test_empty_value_has_no_observation(owid_output: pd.DataFrame) -> None:
    values = annual_values(owid_output)

    assert ("MLT", 2008, "wind_electricity_twh") not in values
    assert ("MLT", 2008, "solar_electricity_twh") in values
