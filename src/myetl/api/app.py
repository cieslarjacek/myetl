"""FastAPI routes: start a run, follow its log, download the CSV.

1. ``GET /health``: the service answers.
2. ``POST /runs``: start a run, or join the one in progress (202).
3. ``GET /runs/{run_id}?log_offset=N``: status and log lines from N on;
   poll it until the status is no longer ``running``.
4. ``GET /output``: the latest CSV.

Runs and their logs live in memory, so the server must run one worker
process (``make serve``).
"""

__all__ = [
    "HealthResponse",
    "create_app",
    "router",
]

import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Final

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import FileResponse

from myetl import __version__
from myetl.api.runs import (
    RunRegistry,
    RunStatusView,
    RunView,
    UnknownRunError,
)
from myetl.etl import EtlJob, EtlSettings, FetcherFactory
from myetl.http_client import HttpFetcher

#: Media type of the output CSV.
CSV_MEDIA_TYPE: Final[str] = "text/csv"

router = APIRouter()


@dataclass(frozen=True, slots=True)
class HealthResponse:
    """Answer of ``GET /health``.

    Attributes:
        status: Always ``"ok"``.
    """

    status: str


def create_app(
    environment: Mapping[str, str] = os.environ,
    fetcher_factory: FetcherFactory = HttpFetcher,
) -> FastAPI:
    """Return the API, with runs configured from the environment.

    Args:
        environment: Environment variables with the cache and output
            directories (``MYETL_CACHE_DIR``, ``MYETL_OUTPUT_DIR``).
        fetcher_factory: Opens the URL fetcher of each run.

    Returns:
        The FastAPI application.
    """
    settings = EtlSettings.from_environment(environment)
    app = FastAPI(title="myetl", version=__version__)
    app.state.settings = settings
    app.state.run_registry = RunRegistry(EtlJob(settings, fetcher_factory).run)
    app.include_router(router)
    return app


def get_settings(request: Request) -> EtlSettings:
    """Return the settings the app was created with."""
    settings: EtlSettings = request.app.state.settings
    return settings


def get_run_registry(request: Request) -> RunRegistry:
    """Return the app's run registry."""
    run_registry: RunRegistry = request.app.state.run_registry
    return run_registry


SettingsDependency = Annotated[EtlSettings, Depends(get_settings)]
RegistryDependency = Annotated[RunRegistry, Depends(get_run_registry)]


@router.get("/health")
def check_health() -> HealthResponse:
    """Answer that the service is up."""
    return HealthResponse(status="ok")


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
def start_run(
    run_registry: RegistryDependency, response: Response
) -> RunStatusView:
    """Start a run, or join the one in progress.

    The ``Location`` header points to the run's status. The answer
    holds only the fields of :class:`RunStatusView`: FastAPI drops the
    other fields of the :class:`RunView` returned here.
    """
    run_id = run_registry.start_run()
    response.headers["Location"] = f"/runs/{run_id}"
    return run_registry.view_run(run_id)


@router.get("/runs/{run_id}")
def read_run(
    run_id: str,
    run_registry: RegistryDependency,
    log_offset: Annotated[int, Query(ge=0)] = 0,
) -> RunView:
    """Return a run's status and its log lines from ``log_offset`` on.

    Raises:
        HTTPException: 404 if no run has this ID.
    """
    try:
        return run_registry.view_run(run_id, log_offset)
    except UnknownRunError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error


@router.get("/output", response_class=FileResponse)
def download_output(settings: SettingsDependency) -> FileResponse:
    """Return the latest CSV.

    Raises:
        HTTPException: 404 before the first successful run.
    """
    output_path = settings.output_path
    if not output_path.is_file():
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "no output yet: no run has succeeded"
        )

    return _create_csv_response(output_path)


def _create_csv_response(
    output_path: Path, media_type: str = CSV_MEDIA_TYPE
) -> FileResponse:
    """Return the CSV as a download named after the day it was written.

    Args:
        output_path: Path of the output CSV.
        media_type: Media type of the CSV.

    Returns:
        The file response.
    """
    return FileResponse(
        output_path,
        media_type=media_type,
        filename=_name_download(output_path),
    )


def _name_download(output_path: Path) -> str:
    """Return the download name, e.g. ``myetl-2026-11-30.csv``.

    Args:
        output_path: Path of the output CSV.

    Returns:
        The file name with the UTC date of its last change added.
    """
    changed_at = datetime.fromtimestamp(output_path.stat().st_mtime, UTC)
    changed_on = changed_at.date().isoformat()
    return f"{output_path.stem}-{changed_on}{output_path.suffix}"
