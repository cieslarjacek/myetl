"""Checks that versions pinned in more than one file agree.

A bump of one copy, by hand or by Dependabot, does not change the
others, and nothing else fails when they drift apart: CI would run a
different uv or Python version from the image. See "Coupled pins" in
docs/ci-cd-maintenance.md.

The files are read as text: the project has no YAML parser, and the
patterns below match the layout the files use.
"""

import re
from itertools import pairwise
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPOSITORY_ROOT / "Dockerfile"
PYTHON_VERSION_FILE = REPOSITORY_ROOT / ".python-version"
WORKFLOW_DIR = REPOSITORY_ROOT / ".github" / "workflows"

# Tag of a Dockerfile image ARG:
# `ARG NAME=registry/image:TAG@sha256:...`.
IMAGE_TAG_PATTERN = r"^ARG {arg}=[^:\s]+:(?P<tag>[^@\s]+)@sha256:"
# Start of a workflow step: a list item under `steps:`.
STEP_START = re.compile(r"^[ \t]+- ", re.MULTILINE)
SETUP_UV_ACTION = "astral-sh/setup-uv@"
SETUP_UV_VERSION = re.compile(
    r'^\s+version: "(?P<version>[^"]+)"', re.MULTILINE
)
# Major.minor of a Python version or image tag, e.g. 3.14 in
# 3.14.11-slim-trixie.
PYTHON_MINOR_VERSION = re.compile(r"^(?P<minor>\d+\.\d+)")


def _dockerfile_image_tag(arg_name: str) -> str:
    pattern = re.compile(IMAGE_TAG_PATTERN.format(arg=arg_name), re.MULTILINE)
    tag_match = pattern.search(DOCKERFILE.read_text(encoding="utf-8"))
    assert tag_match, f"{DOCKERFILE}: no pinned ARG {arg_name}"
    return tag_match["tag"]


def _workflow_steps(workflow_text: str) -> list[tuple[int, str]]:
    """Split a workflow into steps, paired with their line numbers."""
    step_starts = [step.start() for step in STEP_START.finditer(workflow_text)]
    step_bounds = pairwise([*step_starts, len(workflow_text)])
    return [
        (
            workflow_text.count("\n", 0, step_start) + 1,
            workflow_text[step_start:step_end],
        )
        for step_start, step_end in step_bounds
    ]


def _setup_uv_version(step_text: str) -> str | None:
    version_match = SETUP_UV_VERSION.search(step_text)
    return version_match["version"] if version_match else None


def _setup_uv_versions() -> dict[str, str | None]:
    """Map each setup-uv step, as `file:line`, to its version."""
    return {
        f"{workflow.name}:{line_number}": _setup_uv_version(step_text)
        for workflow in sorted(WORKFLOW_DIR.glob("*.yml"))
        for line_number, step_text in _workflow_steps(
            workflow.read_text(encoding="utf-8")
        )
        if SETUP_UV_ACTION in step_text
    }


def _python_minor_version(version_text: str) -> str:
    minor_match = PYTHON_MINOR_VERSION.match(version_text.strip())
    assert minor_match, f"not a Python version: {version_text!r}"
    return minor_match["minor"]


def test_workflows_set_up_uv() -> None:
    assert _setup_uv_versions(), f"no {SETUP_UV_ACTION} step in {WORKFLOW_DIR}"


def test_setup_uv_steps_pin_the_dockerfile_uv_version() -> None:
    image_uv_version = _dockerfile_image_tag("UV_IMAGE")

    mismatched_steps = {
        step: version
        for step, version in _setup_uv_versions().items()
        if version != image_uv_version
    }

    assert not mismatched_steps, (
        f"Dockerfile UV_IMAGE has uv {image_uv_version}; "
        f"setup-uv steps differ: {mismatched_steps}"
    )


def test_python_image_matches_python_version_file() -> None:
    image_tag = _dockerfile_image_tag("PYTHON_IMAGE")
    pinned_version = PYTHON_VERSION_FILE.read_text(encoding="utf-8")

    assert _python_minor_version(image_tag) == _python_minor_version(
        pinned_version
    ), f"Dockerfile PYTHON_IMAGE {image_tag}; .python-version {pinned_version}"
