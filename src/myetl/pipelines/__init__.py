"""Source pipelines: each source's snapshot as annual observations.

1. :mod:`~myetl.pipelines.source_pipeline`: :class:`SourcePipeline`,
   a reader and transformers run on the responses of a snapshot.
2. :mod:`~myetl.pipelines.owid`, :mod:`~myetl.pipelines.eurostat` and
   :mod:`~myetl.pipelines.worldbank`: the configured pipelines of each
   source, as data.
3. :mod:`~myetl.pipelines.output_df`: every source's observations
   as the output data frame, one row per country and year, and its CSV.

Every pipeline returns observations for the countries in scope, keyed
by ISO3 code, one value per year from
:data:`myetl.scope.DEFAULT_FIRST_YEAR`, with output column names as
variables.
"""

__all__ = ["SourcePipeline"]

from myetl.pipelines.source_pipeline import SourcePipeline
