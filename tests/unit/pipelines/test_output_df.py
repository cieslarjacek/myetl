"""Unit tests for ``myetl.pipelines.output_df``.

Most tests build the data frame from a few hand-made observations with a
small scope; the last section runs the whole transform step on the
recorded fixtures, whose expected values were read from
``tests/fixtures`` by hand.
"""

import pickle
from collections.abc import Iterable

import pandas as pd
import pytest
from observation_dfs import ObservationRow, observation_df
from recorded_snapshots import load_recorded_snapshot

from myetl.extract import Snapshot
from myetl.pipelines.output_df import (
    ELECTRICITY_PER_CAPITA_COLUMN,
    OUTPUT_COLUMNS,
    SOURCE_PIPELINES,
    KeyColumn,
    MissingSnapshotError,
    NoObservationsError,
    OutputColumn,
    build_output_df,
    format_csv,
    run_source_pipelines,
    transform_snapshots,
)
from myetl.scope import COUNTRIES, Country

SMALL_SCOPE = (Country("BEL", "Belgium"), Country("AUT", "Austria"))
SMALL_COLUMNS = (
    OutputColumn("generation_twh", decimals=3),
    OutputColumn("population", decimals=0),
)
KEY_NAMES = ["country_iso3", "country_name", "year"]


def build_small_df(rows: Iterable[ObservationRow]) -> pd.DataFrame:
    """Build the output data frame of two countries from 2020 on."""
    return build_output_df(
        observation_df(rows),
        countries=SMALL_SCOPE,
        first_year=2020,
        output_columns=SMALL_COLUMNS,
        derived_steps=(),
    )


# --------------------------------------------------------------------
# Grid and keys
# --------------------------------------------------------------------


def test_grid_has_every_country_and_year_sorted() -> None:
    output_df = build_small_df([("AUT", 2021, 1, "generation_twh", 1.0)])

    keys = output_df.loc[:, ["country_iso3", "year"]]
    assert keys.values.tolist() == [
        ["AUT", 2020],
        ["AUT", 2021],
        ["BEL", 2020],
        ["BEL", 2021],
    ]


def test_grid_ends_at_latest_year_with_a_value() -> None:
    output_df = build_small_df(
        [
            ("AUT", 2020, 1, "generation_twh", 1.0),
            ("BEL", 2023, 1, "population", 5.0),
        ]
    )

    assert output_df["year"].max() == 2023


def test_value_no_source_has_is_missing() -> None:
    output_df = build_small_df([("AUT", 2020, 1, "generation_twh", 1.0)])

    belgium = output_df[output_df["country_iso3"] == "BEL"]
    assert belgium["generation_twh"].isna().all()
    assert belgium["population"].isna().all()


def test_key_columns_come_first_then_output_order() -> None:
    output_df = build_small_df([("AUT", 2020, 1, "population", 5.0)])

    assert list(output_df.columns) == [
        *KEY_NAMES,
        "generation_twh",
        "population",
    ]


def test_country_name_comes_from_country_table() -> None:
    output_df = build_small_df([("AUT", 2020, 1, "population", 5.0)])

    names = dict(
        zip(output_df["country_iso3"], output_df["country_name"], strict=True)
    )
    assert names == {"AUT": "Austria", "BEL": "Belgium"}


def test_variable_without_output_column_is_dropped() -> None:
    output_df = build_small_df(
        [
            ("AUT", 2020, 1, "population", 5.0),
            ("AUT", 2020, 1, "gdp_twh", 9.0),
        ]
    )

    assert "gdp_twh" not in output_df.columns


def test_no_observation_fails() -> None:
    with pytest.raises(NoObservationsError, match="from 2020 on"):
        build_small_df([])


def test_only_observations_before_first_year_fail() -> None:
    with pytest.raises(NoObservationsError):
        build_small_df([("AUT", 2019, 1, "population", 5.0)])


# --------------------------------------------------------------------
# Rounding and derived columns
# --------------------------------------------------------------------


def test_values_are_rounded_to_column_decimals() -> None:
    output_df = build_small_df([("AUT", 2020, 1, "generation_twh", 1.23456)])

    assert output_df["generation_twh"].iloc[0] == 1.235


def test_column_without_decimals_is_integer() -> None:
    output_df = build_small_df([("AUT", 2020, 1, "population", 1234.4)])

    assert output_df["population"].dtype == "Int64"
    assert output_df["population"].iloc[0] == 1234
    assert output_df["population"].isna().iloc[1:].all()


def test_negative_decimals_are_rejected() -> None:
    with pytest.raises(ValueError, match="population: decimals"):
        OutputColumn("population", decimals=-1)


def test_electricity_per_capita_is_generation_over_population() -> None:
    output_df = build_output_df(
        observation_df(
            [
                ("GRC", 2008, 1, "electricity_generation_twh", 62.18),
                ("GRC", 2008, 1, "population", 11077841.0),
            ]
        )
    )

    greece = output_df[output_df["country_iso3"] == "GRC"]
    per_capita = greece[ELECTRICITY_PER_CAPITA_COLUMN].iloc[-1]
    assert per_capita == round(62.18 * 1_000_000 / 11077841, 3)


def test_electricity_per_capita_without_population_is_missing() -> None:
    output_df = build_output_df(
        observation_df([("GRC", 2008, 1, "electricity_generation_twh", 62.18)])
    )

    assert output_df[ELECTRICITY_PER_CAPITA_COLUMN].isna().all()


# --------------------------------------------------------------------
# CSV
# --------------------------------------------------------------------


def test_csv_has_header_empty_fields_and_integers() -> None:
    output_df = build_small_df(
        [
            ("AUT", 2020, 1, "generation_twh", 1.5),
            ("AUT", 2020, 1, "population", 1234.0),
        ]
    )

    csv_lines = format_csv(output_df).decode("utf-8").split("\n")

    assert csv_lines[0] == (
        "country_iso3,country_name,year,generation_twh,population"
    )
    assert csv_lines[1] == "AUT,Austria,2020,1.5,1234"
    assert csv_lines[2] == "BEL,Belgium,2020,,"
    assert csv_lines[-1] == ""


# --------------------------------------------------------------------
# Source pipelines
# --------------------------------------------------------------------


def test_missing_snapshot_fails_naming_the_source() -> None:
    snapshots = {"owid": load_recorded_snapshot("owid")}

    with pytest.raises(MissingSnapshotError, match="eurostat"):
        run_source_pipelines(snapshots)


def test_missing_snapshot_error_survives_pickling() -> None:
    error = MissingSnapshotError(("eurostat", "worldbank"))

    # Safe: the bytes come from ``pickle.dumps`` one call earlier.
    restored = pickle.loads(pickle.dumps(error))  # noqa: S301

    assert str(restored) == str(error)


def test_no_observations_error_survives_pickling() -> None:
    error = NoObservationsError(2000)

    # Safe: the bytes come from ``pickle.dumps`` one call earlier.
    restored = pickle.loads(pickle.dumps(error))  # noqa: S301

    assert str(restored) == str(error)


# --------------------------------------------------------------------
# Recorded fixtures
# --------------------------------------------------------------------


@pytest.fixture(scope="module")
def recorded_snapshots() -> dict[str, Snapshot]:
    """Snapshot of every source from the recorded fixtures."""
    return {
        source_name: load_recorded_snapshot(source_name)
        for source_name in SOURCE_PIPELINES
    }


@pytest.fixture(scope="module")
def transform_output(recorded_snapshots: dict[str, Snapshot]) -> pd.DataFrame:
    """The output data frame made from the recorded fixtures."""
    return transform_snapshots(recorded_snapshots)


def test_pipelines_produce_every_output_column_but_the_derived_one(
    recorded_snapshots: dict[str, Snapshot],
) -> None:
    long_df = run_source_pipelines(recorded_snapshots)

    assert set(long_df["variable"]) == {
        column.name
        for column in OUTPUT_COLUMNS
        if column.name != ELECTRICITY_PER_CAPITA_COLUMN
    }


def test_output_has_24_columns_in_contract_order(
    transform_output: pd.DataFrame,
) -> None:
    assert list(transform_output.columns) == [
        *(str(key_column) for key_column in KeyColumn),
        *(column.name for column in OUTPUT_COLUMNS),
    ]
    assert len(transform_output.columns) == 24


def test_output_has_every_country_from_2000_to_latest_fixture_year(
    transform_output: pd.DataFrame,
) -> None:
    years = range(2000, 2018)  # nrg_cb_pem fixture ends in 2017

    assert len(transform_output) == len(COUNTRIES) * len(years)
    assert set(transform_output["year"]) == set(years)


def test_output_values_match_fixtures(
    transform_output: pd.DataFrame,
) -> None:
    greece = transform_output.set_index(["country_iso3", "year"]).loc["GRC"]

    assert greece.loc[2008, "electricity_generation_twh"] == 62.18
    assert greece.loc[2008, "household_price_eur_per_kwh"] == 0.1073
    assert greece.loc[2008, "population"] == 11077841
    assert greece.loc[2008, ELECTRICITY_PER_CAPITA_COLUMN] == 5.613
    assert greece.loc[2017, "net_generation_eurostat_twh"] == 51.48
    assert greece["electricity_generation_twh"].isna().loc[2017]
