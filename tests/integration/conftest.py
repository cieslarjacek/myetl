"""Fixtures that run the service image in Docker, offline.

The tests start their own containers, on ports Docker picks and with
their own data directories, so they never touch the containers of
``make docker-run``. INTEGRATION_IMAGE names the image to test
(default ``myetl:dev``, built by ``make docker-build``). When
INTEGRATION_LOG_DIRECTORY is set, each service container's log is
saved there before the container is removed.
"""

import os
from collections.abc import Iterator, Sequence
from pathlib import Path

import httpx2
import pytest
from service_containers import (
    RunBody,
    RunningService,
    create_data_directory,
    list_source_names,
    mount_data_directory,
    name_container,
    publish_on_loopback,
    read_published_url,
    run_docker,
    save_container_log,
    wait_for_finish,
    wait_until_healthy,
)

from myetl.extract import utc_now

IMAGE_VARIABLE = "INTEGRATION_IMAGE"
DEFAULT_IMAGE = "myetl:dev"
LOG_DIRECTORY_VARIABLE = "INTEGRATION_LOG_DIRECTORY"
REQUEST_TIMEOUT_SECONDS = 30.0


@pytest.fixture(scope="session")
def image() -> str:
    """The image under test."""
    return os.environ.get(IMAGE_VARIABLE, DEFAULT_IMAGE)


@pytest.fixture(scope="session")
def log_directory() -> Path | None:
    """Where container logs are saved; ``None`` when none are kept."""
    configured_directory = os.environ.get(LOG_DIRECTORY_VARIABLE, "")
    if not configured_directory:
        return None
    return Path(configured_directory)


@pytest.fixture
def data_directory(tmp_path: Path) -> Path:
    """A data directory holding fresh snapshots of the fixtures."""
    return create_data_directory(tmp_path, utc_now())


@pytest.fixture(scope="module")
def service(
    image: str,
    log_directory: Path | None,
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[RunningService]:
    """A service container on a loopback port Docker picks."""
    service_data_directory = create_data_directory(
        tmp_path_factory.mktemp("service"), utc_now()
    )
    container_name = name_container()
    run_docker(
        "run",
        "--detach",
        "--name",
        container_name,
        *publish_on_loopback(),
        *mount_data_directory(service_data_directory),
        image,
    )
    try:
        running_service = RunningService(
            read_published_url(container_name), container_name
        )
        wait_until_healthy(running_service)
        yield running_service
    finally:
        if log_directory is not None:
            save_container_log(container_name, log_directory)
        run_docker("rm", "--force", container_name)


@pytest.fixture(scope="module")
def client(service: RunningService) -> Iterator[httpx2.Client]:
    """An HTTP client of the service container."""
    with httpx2.Client(
        base_url=service.base_url, timeout=REQUEST_TIMEOUT_SECONDS
    ) as service_client:
        yield service_client


@pytest.fixture(scope="module")
def finished_run(client: httpx2.Client) -> RunBody:
    """A run started through the API and followed until it finished."""
    run_id = client.post("/runs").json()["run_id"]
    return wait_for_finish(client, run_id)


@pytest.fixture
def source_names() -> Sequence[str]:
    """Names of the pipeline's sources."""
    return list_source_names(utc_now().year)
