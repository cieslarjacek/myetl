"""Unit tests for ``myetl.load``."""

import stat
from pathlib import Path

from myetl.load import (
    DEFAULT_OUTPUT_DIRECTORY,
    OUTPUT_DIRECTORY_VARIABLE,
    WRITTEN_FILE_MODE,
    get_output_directory,
    write_file_atomically,
)


def test_output_directory_comes_from_environment() -> None:
    environment = {OUTPUT_DIRECTORY_VARIABLE: "/srv/myetl/output"}

    assert get_output_directory(environment) == Path("/srv/myetl/output")


def test_unset_output_directory_is_the_default() -> None:
    assert get_output_directory({}) == DEFAULT_OUTPUT_DIRECTORY


def test_empty_output_directory_is_the_default() -> None:
    environment = {OUTPUT_DIRECTORY_VARIABLE: ""}

    assert get_output_directory(environment) == DEFAULT_OUTPUT_DIRECTORY


def test_write_creates_missing_directories(tmp_path: Path) -> None:
    file_path = tmp_path / "data" / "output" / "myetl.csv"

    write_file_atomically(b"year\n2008\n", file_path)

    assert file_path.read_bytes() == b"year\n2008\n"


def test_write_replaces_existing_file(tmp_path: Path) -> None:
    file_path = tmp_path / "myetl.csv"
    file_path.write_bytes(b"old\n")

    write_file_atomically(b"new\n", file_path)

    assert file_path.read_bytes() == b"new\n"


def test_write_leaves_no_temporary_file(tmp_path: Path) -> None:
    write_file_atomically(b"year\n", tmp_path / "myetl.csv")

    assert [path.name for path in tmp_path.iterdir()] == ["myetl.csv"]


def test_written_file_is_readable_by_other_users(tmp_path: Path) -> None:
    file_path = tmp_path / "myetl.csv"

    write_file_atomically(b"year\n", file_path)

    assert stat.S_IMODE(file_path.stat().st_mode) == WRITTEN_FILE_MODE


def test_replaced_file_gets_written_file_mode(tmp_path: Path) -> None:
    file_path = tmp_path / "myetl.csv"
    file_path.write_bytes(b"old\n")
    file_path.chmod(0o600)

    write_file_atomically(b"new\n", file_path)

    assert stat.S_IMODE(file_path.stat().st_mode) == WRITTEN_FILE_MODE
