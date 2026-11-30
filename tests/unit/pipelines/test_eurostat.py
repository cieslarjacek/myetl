"""Unit tests for ``myetl.pipelines.eurostat`` on the recorded fixtures.

Expected values were read from ``tests/fixtures/eurostat`` by hand.
The price fixture ends at 2009-S1 and the generation fixture at
2018-06, so those years are incomplete.
"""

import logging

import pytest
from observation_dfs import annual_values
from recorded_snapshots import load_recorded_snapshot

from myetl import scope
from myetl.extract import Snapshot
from myetl.pipelines import eurostat

RES_SHARE, HOUSEHOLD_PRICE, MONTHLY_GENERATION = eurostat.PIPELINES


@pytest.fixture(scope="module")
def eurostat_snapshot() -> Snapshot:
    """The recorded Eurostat snapshot."""
    return load_recorded_snapshot("eurostat")


def test_pipelines_read_their_datasets() -> None:
    assert [pipeline.resource_codes for pipeline in eurostat.PIPELINES] == [
        ("nrg_ind_ren",),
        ("nrg_pc_204",),
        ("nrg_cb_pem",),
    ]


def test_countries_are_mapped_from_labels_to_iso3(
    eurostat_snapshot: Snapshot,
) -> None:
    res_share_output = RES_SHARE.run(eurostat_snapshot)

    assert set(res_share_output["country"]) == scope.ISO3_BY_ISO3.keys()


def test_annual_shares_are_taken_as_published(
    eurostat_snapshot: Snapshot,
) -> None:
    values = annual_values(RES_SHARE.run(eurostat_snapshot))

    assert values["GRC", 2008, "res_share_overall_pct"] == 8.183
    assert values["GRC", 2009, "res_share_electricity_pct"] == 11.016


def test_annual_price_is_mean_of_both_halves(
    eurostat_snapshot: Snapshot,
) -> None:
    values = annual_values(HOUSEHOLD_PRICE.run(eurostat_snapshot))

    eur_price = values["GRC", 2008, "household_price_eur_per_kwh"]
    pps_price = values["GRC", 2008, "household_price_pps_per_kwh"]
    assert eur_price == pytest.approx((0.1047 + 0.1099) / 2)
    assert pps_price == pytest.approx((0.1167 + 0.1225) / 2)


def test_year_with_one_half_has_no_price(eurostat_snapshot: Snapshot) -> None:
    price_output = HOUSEHOLD_PRICE.run(eurostat_snapshot)

    assert set(price_output["year"]) == {2008}


def test_annual_generation_is_sum_of_months_in_twh(
    eurostat_snapshot: Snapshot,
) -> None:
    values = annual_values(MONTHLY_GENERATION.run(eurostat_snapshot))

    total = values["GRC", 2017, "net_generation_eurostat_twh"]
    renewables = values["GRC", 2017, "renewables_generation_eurostat_twh"]
    assert total == pytest.approx(51.479613)
    assert renewables == pytest.approx(14.836223)


def test_fossil_generation_is_combustible_minus_renewable_combustible(
    eurostat_snapshot: Snapshot,
) -> None:
    values = annual_values(MONTHLY_GENERATION.run(eurostat_snapshot))

    fossil = values["GRC", 2017, eurostat.FOSSIL_GENERATION_COLUMN]
    assert fossil == pytest.approx(36.63255)


def test_month_gap_leaves_year_empty_with_warning(
    eurostat_snapshot: Snapshot, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        values = annual_values(MONTHLY_GENERATION.run(eurostat_snapshot))

    assert ("NLD", 2017, eurostat.FOSSIL_GENERATION_COLUMN) not in values
    assert ("NLD", 2017, "net_generation_eurostat_twh") in values
    assert "nrg_cb_pem: NLD CF_R 2017 lacks sub-periods [7]" in caplog.text


def test_incomplete_year_has_no_generation(
    eurostat_snapshot: Snapshot,
) -> None:
    generation_output = MONTHLY_GENERATION.run(eurostat_snapshot)

    assert set(generation_output["year"]) == {2017}
