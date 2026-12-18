# CI/CD maintenance

How to update the pinned versions the workflows and the Dockerfile
depend on, and how to diagnose a CI or CD run. The workflows themselves
are described in the [README](../README.md#development).

The commands run on a workstation with git, Docker (with Buildx) and
the GitHub CLI `gh`. `REPO` stands for `cieslarjacek/myetl`.

## Bump a pinned action

Every third-party action is pinned by the SHA of its release commit,
with the version in a comment (e.g. `uses: owner/action@<sha> # vX.Y.Z`).
The comment lets a reader, and Dependabot, see the version.

1. Read the commit of the release tag:

   ```bash
   # An annotated tag lists two lines: the tag object, then "^{}", the
   # commit it points to. A lightweight tag lists one line, the commit.
   # The last line is the commit in both cases.
   git ls-remote https://github.com/OWNER/ACTION \
     'refs/tags/vX.Y.Z' 'refs/tags/vX.Y.Z^{}' | tail -n 1
   ```

2. Put that SHA in every `uses:` line of the action, in all workflows,
   and update the `# vX.Y.Z` comment.
3. Read the action's release notes for changed inputs or defaults, and
   compare its `action.yml` between the two SHAs.
4. Check for a coupled pin (see [Coupled pins](#coupled-pins)).

Example: `anchore/scan-action@<sha> # v7.4.3` in `ci.yml` is an annotated tag.
Its tag object is `82049099…` and the pin is the commit it points to - `11983a51…`.

## Bump a base image

The Dockerfile pins `PYTHON_IMAGE` and `UV_IMAGE` by tag and digest.
Update both parts together.

1. Read the index digest of the new tag:

   ```bash
   # Read the Digest: line. The --format '{{.Manifest.Digest}}' option
   # has printed the Name: header instead on some buildx versions.
   docker buildx imagetools inspect IMAGE:TAG | awk '/^Digest:/ {print $2; exit}'
   ```

2. Check that the pinned reference reports the expected version:

   ```bash
   # Python image: expect "Python X.Y.Z".
   docker run --rm "python:TAG@sha256:DIGEST" python --version
   # uv image: the image holds only the uv binary, which is the
   # entrypoint; expect "uv X.Y.Z".
   docker run --rm "ghcr.io/astral-sh/uv:TAG@sha256:DIGEST" --version
   ```

3. Put `TAG@sha256:DIGEST` in the Dockerfile's `ARG` line.
4. Check for a coupled pin (see [Coupled pins](#coupled-pins)).
5. In the pull request, the **Scan image** job lists the findings of
   the new image; **Build image** and **Run integration tests** must
   pass.

## Coupled pins

Some versions are written in more than one file. A bump of one, by
hand or by Dependabot, does not change the others, and nothing fails
when they drift apart: CI simply runs a different version from the
image. Change them in one pull request.

| Version | Where |
|---|---|
| uv | `UV_IMAGE` in `Dockerfile`; `version:` of every `astral-sh/setup-uv` step (`ci.yml` three times, `deploy.yml` once); the `uv_build` range and `required-version` in `pyproject.toml` when the minor version changes |
| Python | `PYTHON_IMAGE` in `Dockerfile`; `.python-version`; `requires-python` in `pyproject.toml` when the minor version changes |

Find every occurrence before committing:

```bash
grep -rn 'X.Y.Z' Dockerfile pyproject.toml .python-version .github/workflows
```

## Read a job's log

`gh run view RUN_ID --log` can return no usable text. Read one job's
log through the API instead:

```bash
# The job ID of the job by its name, then its plain-text log.
JOB_ID=$(gh run view RUN_ID --repo REPO --json jobs \
  --jq '.jobs[] | select(.name == "Run integration tests") | .databaseId')
gh api "repos/REPO/actions/jobs/${JOB_ID}/logs" | grep -E 'PATTERN'
```

The job names are the ones in the README's job tables. A job of the
reusable `deploy.yml` workflow is named
`Deploy to dev / Test and promote image` (and so on for test and prod).

## No CD run after a merge

CD starts on the `push` event of the merge commit. GitHub can deliver
that event late during a webhook incident; a late event still starts
its own run.

1. Check that the push event exists and that a run started:

   ```bash
   # A PushEvent for the merge commit must follow the merged PR event.
   gh api "repos/REPO/events" \
     --jq '.[] | select(.type == "PushEvent") | .payload.head'
   gh run list --repo REPO --commit MERGE_SHA
   ```

2. If neither shows up, check
   [githubstatus.com](https://www.githubstatus.com/) for an incident
   affecting Webhooks or Actions, and wait for it to end (or about 30
   minutes) before doing anything else.

## Add a secret to the deploy workflow

`deploy.yml` is a reusable workflow: it receives only the secrets it
declares under `on.workflow_call.secrets`, and only when the calling
job in `cd.yml` passes them. A secret that is set in the environment
but not declared and passed arrives empty. The **Deploy to the server**
step then stops at its guard (`secret SERVER_SSH_KEY is not set`)
before any SSH connection, as on the first deploy after PR #28; PR #29
fixed it.

To add a secret:

1. Create it in the GitHub environment that needs it (Settings,
   Environments).
2. Declare it under `on.workflow_call.secrets` in `deploy.yml`.
3. Pass it in the `secrets:` block of each calling job in `cd.yml`.
4. Read it in the step through `env:`, never by `${{ }}` inside `run:`.
