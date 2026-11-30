"""A reader and transformers run on the responses of a snapshot."""

__all__ = ["SourcePipeline"]

from dataclasses import dataclass

import pandas as pd

from myetl.extract import Snapshot
from myetl.transform.readers import Reader
from myetl.transform.steps import DfStep


@dataclass(frozen=True, slots=True)
class SourcePipeline:
    """Steps from some resources of a snapshot to observations.

    Attributes:
        resource_codes: Resources read together, e.g. a Eurostat
            dataset code or the codes of two World Bank indicators.
        reader: Turns the responses into one data frame.
        steps: Transformers applied in order.

    Raises:
        ValueError: If no resource code is given.
    """

    resource_codes: tuple[str, ...]
    reader: Reader
    steps: tuple[DfStep, ...]

    def __post_init__(self) -> None:
        """Reject a pipeline that reads nothing."""
        if not self.resource_codes:
            raise ValueError("a source pipeline needs a resource code")

    def run(self, snapshot: Snapshot) -> pd.DataFrame:
        """Return the observations made from the snapshot's responses.

        Args:
            snapshot: Snapshot holding every resource in
                :attr:`resource_codes`.

        Returns:
            The data frame returned by the last step.

        Raises:
            MissingResourceError: If the snapshot lacks a resource.
        """
        responses = [
            response
            for resource_code in self.resource_codes
            for response in snapshot.select_responses(resource_code)
        ]
        df = self.reader.read(responses)

        for step in self.steps:
            df = step.apply(df)

        return df
