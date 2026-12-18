# myetl

ETL pipeline for EU/EEA electricity data: renewables vs fossil fuels, by
country and year. It extracts data from three public sources, transforms and
merges them into one table, and serves the pipeline through an internal
FastAPI service that a portfolio Shiny app calls to run it and download the
result as CSV.

> **Status:** the pipeline runs from the command line, the API and the
> Docker image, with CI, security checks and CD to dev, test and prod;
> the Shiny app follows.

## Data sources

| Source | Content | Access | Licence |
|---|---|---|---|
| Our World in Data, energy dataset (based on Ember) | Electricity generation by source, shares, carbon intensity | CSV download | CC BY 4.0 |
| Eurostat (`nrg_ind_ren`, `nrg_pc_204`, `nrg_cb_pem`) | Official renewable-energy share, semi-annual household electricity prices, monthly net generation | SDMX API (CSV) | Reuse with acknowledgement (Decision 2011/833/EU) |
| World Bank, World Development Indicators | GDP (PPP), population | REST API (paginated JSON) | CC BY 4.0 |

Raw data is fetched as broadly as it comes (whole files, all countries and
aggregates); the pipeline selects, matches countries by name or code,
aggregates monthly and semi-annual data to years and derives per-capita
values. Output scope: EU27 + Norway + Iceland, from 2000, one row per
country and year.
Requests, licences, attribution and the output columns are specified in
[docs/data-contract.md](docs/data-contract.md).

## Usage

Requirements: [uv](https://docs.astral.sh/uv/) and GNU Make (see
[Development](#development)). A run needs network access to the three
sources.

### Run once from the command line

```bash
make sync   # once: create .venv from uv.lock
make run    # same as: uv run --locked python -m myetl
```

The run downloads every source, builds the output and writes
`data/output/myetl.csv`. Progress goes to the console. Exit code 0 means
the CSV was written; 1 means the run failed and the previous CSV, if
any, was left as it was.

| Environment variable | Default | What it sets |
|---|---|---|
| `MYETL_CACHE_DIR` | `data/cache` | Raw snapshots of the sources, one zip per source |
| `MYETL_OUTPUT_DIR` | `data/output` | Directory of `myetl.csv` |

`--output-dir DIR` overrides `MYETL_OUTPUT_DIR` for one run;
`python -m myetl --help` lists the options.

Snapshots younger than 24 hours are reused without downloading, so a
second run within a day takes seconds. If a download fails, a
snapshot up to 90 days old is used instead, with a warning. See
[docs/data-contract.md](docs/data-contract.md) for the details.

### Run as a service

```bash
make serve   # http://127.0.0.1:8000, docs at /docs
```

| Endpoint | Answer |
|---|---|
| `GET /health` | `{"status": "ok"}` |
| `POST /runs` | `202` and `{"run_id", "status"}`: starts a run, or returns the run already in progress |
| `GET /runs/{run_id}?log_offset=N` | Status (`running`, `succeeded`, `failed`), times and the log lines from line `N` on, plus `next_log_offset` |
| `GET /output` | The latest CSV as `myetl-<date>.csv`; `404` before the first successful run |

A client starts a run, then polls `GET /runs/{run_id}` about once a
second, passing the last `next_log_offset`, until the status is no
longer `running`. Only one run executes at a time; users who start a run
meanwhile follow the same one. Runs and their logs are kept in memory
(the last 20), so the server runs a single worker process. The service
has no authentication: it is meant to be reachable only from the Shiny
app's network.

### Run in Docker

Requirements: Docker with BuildKit (the default since Docker 23).

```bash
make docker-build              # build the image as myetl:dev
make docker-run                # dev: http://127.0.0.1:8000
make docker-promote ENV=test   # re-tag myetl:dev as myetl:test
make docker-run ENV=test       # test: http://127.0.0.1:8001
make docker-promote ENV=prod   # re-tag myetl:test as myetl:prod
make docker-run ENV=prod       # prod: http://127.0.0.1:8002
make docker-stop ENV=prod      # stop and remove one environment
```

`ENV` (`dev`, `test` or `prod`, default `dev`) selects the environment.
Only `dev` is built; `test` and `prod` get the image of the environment
before them, re-tagged, so each runs exactly the image tested before it.
Each environment has its own container (`myetl-<env>`), data volume
(`myetl-<env>-data`, mounted at `/app/data`) and host port, so all three
can run side by side. The volume keeps the snapshots and the CSV when a
container is replaced. The container runs as an unprivileged user (UID
10001) and reports its health from `GET /health`.

The same image runs the ETL once from the command line:

```bash
docker run --rm --volume myetl-dev-data:/app/data myetl:dev python -m myetl
```

`make test-integration` (after `make docker-build`) starts containers of
the image and checks the service, a run and the CSV. The containers get
the recorded fixtures as fresh snapshots, so the tests need no network;
`make test-integration ENV=test` tests `myetl:test`.

## Development

Requirements: [uv](https://docs.astral.sh/uv/) and GNU Make. uv installs the
pinned Python version (3.14) if it is missing.

```bash
make sync    # create .venv from uv.lock
make check   # format check, lint, type check, tests
make help    # list all recipes
make fixtures  # re-record test fixtures from the live sources
```

The CI workflow (`.github/workflows/ci.yml`) runs on every pull request
into `develop` and every Monday on `develop`, because new
vulnerabilities are published without any change here. The first five
jobs start together; the last two wait for the image build and use the
image file it produced:

| Job | Starts | Checks |
|---|---|---|
| **Run checks** | at once | `make check` |
| **Analyze code (python)**, **Analyze code (actions)** | at once | CodeQL on the Python code and the workflows; findings go to the repository's Security tab |
| **Audit dependencies** | at once | `make audit`: pip-audit on every version pinned in `uv.lock` |
| **Build image** | at once | the Dockerfile builds (the image is not pushed) |
| **Run integration tests** | after Build image | `make test-integration` against the built image |
| **Scan image** | after Build image | Grype on the built image: high or critical vulnerabilities that have a fix |

If the integration tests fail, the service containers' logs are kept as
the run's `container-logs` artifact. The two vulnerability checks fail
only on the Monday run. On a pull request they list their findings in
the job log and pass, because a newly published vulnerability is
already in `develop` and should not block unrelated changes; a red
Monday run asks for a `fix/` pull request that updates the base image
or the dependency.

`make lint` (part of `make check`) also runs Ruff's security rules on the
code, hadolint on the Dockerfile and zizmor on the workflows.

The CD workflow (`.github/workflows/cd.yml`) runs after every merge into
`develop`. It builds the image once and pushes it to the GitHub
Container Registry as `ghcr.io/cieslarjacek/myetl:dev-<commit>`, then
deploys that same image, never rebuilt, through three environments:

| Job | Runs | Adds the tag |
|---|---|---|
| **Deploy to dev** | automatically; also starts the image on the server | (`dev-<commit>`, pushed with the image) |
| **Deploy to test** | after dev succeeds | `test-<commit>` |
| **Deploy to prod** | after test succeeds and approval in the `prod` environment | `prod-<version>`, from `pyproject.toml`, and the git tag `v<version>` on the released commit |

Each deployment runs the integration tests against the pushed image,
pinned by its digest, and records the image in the run summary.
**Deploy to dev** then starts that image on the server, over SSH: its
own key may only run a forced command there, which accepts exactly
`deploy dev sha256:<digest>`, records the digest and fails unless the
new container becomes healthy. The service listens on the server's
loopback only (`127.0.0.1:8000`) and on the internal Docker network
`etlnet-dev`, where the Shiny app is to reach it as `http://myetl:8000`.
Test and prod have no server yet. The server side (forced command,
runner, Compose file, one-time setup) is in the private repository
`myserver`. The SSH step needs:

| Name | Kind | Holds |
|---|---|---|
| `SERVER_HOST` | secret of the `dev` environment | the server's address |
| `SERVER_USER` | secret of the `dev` environment | the SSH login user |
| `SERVER_SSH_KEY` | secret of the `dev` environment | the deploy key's private half |
| `SERVER_SSH_HOST_KEY` | repository variable | the server's public ed25519 host key, pinned in `known_hosts` |

A prod tag is never moved, so each prod release needs a new version in
`pyproject.toml`. The build also fills the layer cache that pull
requests into `develop` reuse.

Updating the pinned actions, base images and tool versions, and
diagnosing a CI or CD run, are described in
[docs/ci-cd-maintenance.md](docs/ci-cd-maintenance.md).

### Branches and releases

The project uses trunk-based development: `develop` is the only
long-lived branch and the default branch, and every merge into it is
deployed to dev and test. There is no release branch, because prod gets
the image already tested in dev and test, not a new build.

1. **One short-lived branch per change**, named by its kind:

   | Prefix | For |
   |---|---|
   | `feature/` | new behaviour |
   | `fix/` | a bug, an outdated dependency or base image, a security finding |
   | `refactor/` | a change of structure with the same behaviour |
   | `docs/` | documentation only |
   | `release/` | a version bump for a prod release, e.g. `release/0.1.0` |

2. **Into `develop` only through a pull request.** A ruleset protects
   `develop`: no direct pushes, force pushes or deletion; all CI and
   Security checks must pass; pull requests are squash-merged, so each
   change is one commit on `develop`. Only collaborators can open pull
   requests. The merged branch is deleted automatically.
3. **A release is a version bump.** On an up-to-date `develop`,
   `make start-release VERSION=<version>` creates the branch
   `release/<version>` and sets the new version in `pyproject.toml` and
   `uv.lock`; you commit and push it. After its merge, CD deploys it
   to dev and test, and **Deploy to prod** waits for approval in the
   `prod` environment. Approving it adds the image tag `prod-<version>`
   and the git tag `v<version>` on that commit; the job checks both
   tags first and stops, without promoting anything, if either exists.
4. **Every other merge also reaches the prod approval.** Reject it
   (Review deployments, then Reject): only a new version can be
   released, so approving it would stop at the tag check anyway.

### Conventions

| PEP | Applied as |
|---|---|
| 8 | Code style: 79 characters for code, 72 for docstrings and comments; checked by Ruff and pycodestyle |
| 257 | Docstring basics (Ruff `D` rules); layout follows the Google style guide (`Args:`, `Returns:`, `Raises:`) instead of the `pep257` convention |
| 484, 526, 585, 604 | Type hints everywhere, modern syntax; mypy in strict mode |
| 440 | Version scheme: `X.X.X` releases, `X.X.X.XXXX` DEV builds |
| 517, 518, 621, 639 | `pyproject.toml` build system, metadata and licence expression |
| 561 | Typed package (`py.typed`) |
| 735 | Dev tools in a dependency group |

VS Code: run `make sync` first, then open the folder and install the
recommended extensions (`.vscode/extensions.json`). The workspace settings
point Ruff, mypy and pytest at `.venv`, so the editor uses the same tool
versions as `make check`.

## License

Code: [MIT](LICENSE). Data obtained from the sources above remains subject to
each source's own licence terms.
