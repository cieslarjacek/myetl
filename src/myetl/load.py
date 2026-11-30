"""Load: the output CSV written to the output directory.

One file, ``<directory>/myetl.csv``, replaced atomically on every run:
readers see either the old or the new file, never a partial one.
"""

__all__ = [
    "DEFAULT_OUTPUT_DIRECTORY",
    "OUTPUT_DIRECTORY_VARIABLE",
    "OUTPUT_FILE_NAME",
    "get_output_directory",
    "write_file_atomically",
]

import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Final

#: Environment variable that sets the output directory.
OUTPUT_DIRECTORY_VARIABLE: Final[str] = "MYETL_OUTPUT_DIR"

#: Output directory when the variable is unset, relative to the working
#: directory (``/data/`` is ignored by git).
DEFAULT_OUTPUT_DIRECTORY: Final[Path] = Path("data/output")

#: File name of the output CSV.
OUTPUT_FILE_NAME: Final[str] = "myetl.csv"


def get_output_directory(
    environment: Mapping[str, str],
    directory_variable: str = OUTPUT_DIRECTORY_VARIABLE,
    default_directory: Path = DEFAULT_OUTPUT_DIRECTORY,
) -> Path:
    """Return the output directory configured in ``environment``.

    Args:
        environment: Environment variables, e.g. ``os.environ``.
        directory_variable: Variable that sets the directory.
        default_directory: Directory when the variable is unset or
            empty.

    Returns:
        The configured or the default directory.
    """
    configured_directory = environment.get(directory_variable, "")
    if not configured_directory:
        return default_directory

    return Path(configured_directory)


def write_file_atomically(file_content: bytes, file_path: Path) -> None:
    """Write a file under a temporary name, then rename it into place.

    The parent directory is created if needed. The temporary file sits
    in the same directory, so the rename replaces the old file in one
    step; it is removed if anything fails.

    Args:
        file_content: Bytes to write.
        file_path: Final path of the file.
    """
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary_name = tempfile.mkstemp(
        dir=file_path.parent, prefix=f".{file_path.name}."
    )
    temporary_path = Path(temporary_name)

    try:
        with os.fdopen(file_descriptor, "wb") as temporary_file:
            temporary_file.write(file_content)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, file_path)
    finally:
        # A no-op after a successful rename.
        temporary_path.unlink(missing_ok=True)
