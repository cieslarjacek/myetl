"""Docker helpers for the integration tests of the service image.

The tests run containers offline: the data directory mounted into a
container holds the recorded fixtures as fresh snapshots. A fresh
snapshot is used without downloading, so a run in the container
contacts no source and needs no network beyond loopback.
"""

import dataclasses
import http
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx2
from recorded_snapshots import load_recorded_snapshot

from myetl.extract import (
    DEFAULT_CACHE_DIRECTORY,
    SnapshotCache,
    create_sources,
)
from myetl.load import DEFAULT_OUTPUT_DIRECTORY

DOCKER_EXECUTABLE = "docker"
NAME_PREFIX = "myetl-it"
# Dockerfile: EXPOSE and VOLUME. The container's working directory is
# /app, so its relative data/... directories are inside the volume.
CONTAINER_PORT = "8000/tcp"
CONTAINER_DATA_DIRECTORY = "/app/data"
# Lets the image's user (UID 10001) write lock files and the CSV into a
# directory the host user created; test data only.
SHARED_DIRECTORY_MODE = 0o777
# Start-up takes a few seconds; the margin covers a busy CI runner.
START_TIMEOUT_SECONDS = 60.0
RUN_TIMEOUT_SECONDS = 120.0
POLL_INTERVAL_SECONDS = 0.5
LOG_SUFFIX = ".log"

type RunBody = dict[str, Any]


@dataclasses.dataclass(frozen=True, slots=True)
class RunningService:
    """A service container started for the tests.

    Attributes:
        base_url: Loopback URL of the published port.
        container_name: Name of the container.
    """

    base_url: str
    container_name: str


def run_docker(
    *arguments: str, docker_executable: str = DOCKER_EXECUTABLE
) -> str:
    """Run a docker command and return its standard output."""
    completed = subprocess.run(  # noqa: S603 - fixed docker arguments
        [docker_executable, *arguments],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        message = (
            f"docker {' '.join(arguments)} failed with exit code "
            f"{completed.returncode}: {completed.stderr.strip()}"
        )
        raise RuntimeError(message)
    return completed.stdout.strip()


def read_container_log(
    container_name: str, docker_executable: str = DOCKER_EXECUTABLE
) -> str:
    """Return a container's log: its standard output and error.

    ``docker logs`` replays each stream of the container on its own;
    uvicorn and Python logging write to standard error, so both are
    merged here. If docker fails, its error message is the result, so a
    failing test still shows why no log could be read.
    """
    completed = subprocess.run(  # noqa: S603 - fixed docker arguments
        [docker_executable, "logs", container_name],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    return completed.stdout


def save_container_log(
    container_name: str, log_directory: Path, log_suffix: str = LOG_SUFFIX
) -> None:
    """Write a container's log to ``<log_directory>/<name>.log``."""
    log_directory.mkdir(parents=True, exist_ok=True)
    log_path = log_directory / f"{container_name}{log_suffix}"
    log_path.write_text(read_container_log(container_name))


def name_container(name_prefix: str = NAME_PREFIX) -> str:
    """Return a container name no other test run uses."""
    return f"{name_prefix}-{uuid.uuid4().hex[:8]}"


def list_source_names(current_year: int) -> tuple[str, ...]:
    """Return the names of the pipeline's sources."""
    return tuple(source.name for source in create_sources(current_year))


def create_data_directory(
    working_directory: Path,
    fetched_at: datetime,
    shared_mode: int = SHARED_DIRECTORY_MODE,
) -> Path:
    """Create the directory mounted as the container's data volume.

    The layout matches the container's working directory: the default
    cache and output directories under one ``data`` directory. The
    cache holds every source's recorded fixtures as a snapshot fetched
    at ``fetched_at``; the output directory is empty.

    Returns:
        The data directory; mount it at the container's data path.
    """
    snapshot_cache = SnapshotCache(working_directory / DEFAULT_CACHE_DIRECTORY)
    for source_name in list_source_names(fetched_at.year):
        recorded_snapshot = load_recorded_snapshot(source_name)
        snapshot_cache.write(
            dataclasses.replace(recorded_snapshot, fetched_at=fetched_at)
        )
    output_directory = working_directory / DEFAULT_OUTPUT_DIRECTORY
    output_directory.mkdir(parents=True)
    data_directory = snapshot_cache.directory.parent
    for shared_directory in (
        data_directory,
        snapshot_cache.directory,
        output_directory,
    ):
        shared_directory.chmod(shared_mode)
    return data_directory


def mount_data_directory(
    data_directory: Path,
    container_data_directory: str = CONTAINER_DATA_DIRECTORY,
) -> tuple[str, str]:
    """Return the docker arguments that mount ``data_directory``."""
    return ("--volume", f"{data_directory}:{container_data_directory}")


def publish_on_loopback(
    container_port: str = CONTAINER_PORT,
) -> tuple[str, str]:
    """Return the docker arguments that publish the service port.

    The empty host port lets Docker pick a free one, on loopback only.
    """
    return ("--publish", f"127.0.0.1::{container_port}")


def read_published_url(
    container_name: str, container_port: str = CONTAINER_PORT
) -> str:
    """Return the loopback URL Docker published the service port on."""
    host_address = run_docker("port", container_name, container_port)
    # One line per address family; the tests publish on IPv4 only.
    return f"http://{host_address.splitlines()[0]}"


def wait_until_healthy(
    service: RunningService,
    timeout_seconds: float = START_TIMEOUT_SECONDS,
    poll_interval_seconds: float = POLL_INTERVAL_SECONDS,
) -> None:
    """Poll ``GET /health`` until it answers 200; fail with the logs."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            health_status = httpx2.get(
                f"{service.base_url}/health"
            ).status_code
        except httpx2.TransportError:
            health_status = None
        if health_status == http.HTTPStatus.OK:
            return
        time.sleep(poll_interval_seconds)
    container_log = read_container_log(service.container_name)
    message = (
        f"{service.container_name} not healthy after {timeout_seconds} s; "
        f"log:\n{container_log}"
    )
    raise AssertionError(message)


def wait_for_finish(
    client: httpx2.Client,
    run_id: str,
    timeout_seconds: float = RUN_TIMEOUT_SECONDS,
    poll_interval_seconds: float = POLL_INTERVAL_SECONDS,
) -> RunBody:
    """Poll the run, as the Shiny app does, until it is finished."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        run_body: RunBody = client.get(f"/runs/{run_id}").json()
        if run_body["status"] != "running":
            return run_body
        time.sleep(poll_interval_seconds)
    raise AssertionError(f"run {run_id} still running")
