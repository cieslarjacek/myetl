# Service image: the myetl API served by uvicorn. The same image runs the
# ETL once from the command line: docker run ... <image> python -m myetl
#
# Base images are pinned by tag and digest. Update both together; read
# the digest with: docker buildx imagetools inspect <image>:<tag>
ARG PYTHON_IMAGE=python:3.14.11-slim-trixie@sha256:4f5e968fa5626f4e8cd05b669f930d985d25643c98017d71e4a013f42c5debe0
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af


# ---- uv: only its binary is used ----
FROM ${UV_IMAGE} AS uv


# ---- dependencies: the locked runtime dependencies in a venv ----
FROM ${PYTHON_IMAGE} AS dependencies

COPY --from=uv /uv /usr/local/bin/uv

# UV_COMPILE_BYTECODE: compile .pyc files now for a faster start.
# UV_LINK_MODE=copy: the cache is a separate mount; hard links fail.
# UV_PYTHON_DOWNLOADS=never: use the image's Python, never fetch one.
# UV_PROJECT_ENVIRONMENT: the venv path the runtime stage copies.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /src

# Only pyproject.toml and uv.lock are read, so this stage is rebuilt
# only when they change, not when the source code does.
# --no-default-groups: no dev tools in the image.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --locked --no-default-groups --no-install-project


# ---- project: the myetl package added ----
FROM dependencies AS project

# README.md and LICENSE are part of the package metadata
# (pyproject.toml: readme, license-files), so the build needs them.
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src

# --no-editable: install a copy of the package, not a link to /src,
# which the runtime stage does not have.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-default-groups --no-editable


# ---- runtime: the venv on a clean base, run as an unprivileged user ----
FROM ${PYTHON_IMAGE} AS runtime

# Fixed IDs keep the ownership of the data volume predictable. A new
# named volume takes the owner of /app/data from the image.
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app \
        --no-create-home app \
    && mkdir --parents /app/data \
    && chown app:app /app/data

COPY --from=project /opt/venv /opt/venv

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
# Numeric, so runtimes can check it is not root without /etc/passwd.
USER 10001:10001

# The default cache and output directories (data/cache, data/output)
# are relative to the working directory, so both land in this volume
# and survive a new container.
VOLUME ["/app/data"]
EXPOSE 8000

# The slim image has no curl; the standard library does the request.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]

# --host 0.0.0.0: listen on the container's interface, not only on its
# own loopback, so the published port reaches it.
# --workers 1: runs and their logs live in the memory of one process.
CMD ["uvicorn", "--factory", "myetl.api.app:create_app", \
     "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
