"""Unit tests for ``myetl.pipelines.source_pipeline``."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import pandas as pd
import pytest

from myetl.extract import MissingResourceError, Snapshot
from myetl.pipelines import SourcePipeline
from myetl.sources.response_validation import SourceResponse

FETCHED_AT = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)

SNAPSHOT = Snapshot(
    "worldbank",
    FETCHED_AT,
    (
        SourceResponse("POP", "https://example.test/pop/1", b"pop-1"),
        SourceResponse("GDP", "https://example.test/gdp/1", b"gdp-1"),
        SourceResponse("POP", "https://example.test/pop/2", b"pop-2"),
    ),
)


class ContentReader:
    """Reads each response as one row holding its content."""

    def read(self, responses: Sequence[SourceResponse]) -> pd.DataFrame:
        """Return one ``content`` row per response."""
        return pd.DataFrame(
            {"content": [response.content.decode() for response in responses]}
        )


@dataclass(frozen=True, slots=True)
class SuffixAppender:
    """Appends a suffix to every content."""

    suffix: str

    def apply(self, df: pd.DataFrame) -> pd.DataFrame:
        """Return the data frame with the suffix appended."""
        return df.assign(content=df["content"] + self.suffix)


def test_resources_are_read_in_resource_code_order() -> None:
    pipeline = SourcePipeline(("GDP", "POP"), ContentReader(), ())

    source_df = pipeline.run(SNAPSHOT)

    assert source_df["content"].tolist() == ["gdp-1", "pop-1", "pop-2"]


def test_steps_are_applied_in_order() -> None:
    pipeline = SourcePipeline(
        ("GDP",), ContentReader(), (SuffixAppender("+a"), SuffixAppender("+b"))
    )

    source_df = pipeline.run(SNAPSHOT)

    assert source_df["content"].tolist() == ["gdp-1+a+b"]


def test_missing_resource_fails() -> None:
    pipeline = SourcePipeline(("CO2",), ContentReader(), ())

    with pytest.raises(MissingResourceError, match="'CO2'"):
        pipeline.run(SNAPSHOT)


def test_pipeline_without_resource_code_is_rejected() -> None:
    with pytest.raises(ValueError, match="resource code"):
        SourcePipeline((), ContentReader(), ())
