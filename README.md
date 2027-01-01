# ci

Shared GitHub Actions building blocks for the Tir Lavigny app repositories.

## Calling a workflow

Callers pin the full commit SHA and keep the version as a comment:

```yaml
jobs:
  example:
    permissions:
      contents: read
    uses: tir-lavigny/ci/.github/workflows/dev-tag.yml@3f9c1e5d8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c3d # v1.0.0
    secrets:
      APP_CLIENT_ID: ${{ secrets.APP_CLIENT_ID }}
      APP_PRIVATE_KEY: ${{ secrets.APP_PRIVATE_KEY }}
```

- Never use `@v1` or a branch: a tag can be re-pointed, a SHA cannot. Tags in
  this repository are immutable; a change means a new tag.
- A called workflow reports its check as `<caller job name> / <called job
  name>`. Renaming either job changes the branch-protection context.
- Trigger events, `environment`, `concurrency` and build jobs stay in the
  caller. Concurrency groups owned by a called workflow must not be declared
  again by the caller: the run deadlocks.
- Caller job permissions can only be reduced by the called workflow. Passing
  secrets is always explicit; `secrets: inherit` is not used.

## App token permissions

Tokens that push tags request `contents: write` **and** `workflows: write`.
GitHub rejects an app token creating a tag at a commit whose workflow files
differ from the current default branch: `refusing to allow a GitHub App to
create or update workflow ... without workflows permission`. That is the
normal case for a rev tag built from an old release commit, so a
contents-only token breaks the weekly rebuild.

## Workflows

### `dev-tag.yml`

Tags the caller with the next `vX.Y.Z-dev.N` when the commit range contains
image-relevant changes.

- Inputs: `force` (boolean, default `false`), `ref` (commit to tag; defaults
  to the caller ref, pass the tested head SHA from `workflow_run`).
- Secrets: `APP_CLIENT_ID`, `APP_PRIVATE_KEY`.
- Owns the `dev-tag` concurrency group; `cancel-in-progress: false`.
- Manual dispatch lives in the caller and passes `force: true`.

### `release-pr.yml`

Computes the next release version from the last release tag, renames the
release PR, comments the computation and labels the PR `skip-release-notes`.
The job name is `Compute release version`, which is the required check on the
release branch.

- Trigger stays in the caller (`pull_request`, `opened`/`edited`/`synchronize`).
- Secrets: `APP_CLIENT_ID`, `APP_PRIVATE_KEY`.
- Caller job needs `contents: read` and `pull-requests: write`.
- The label must exist in the caller repository, and its `.github/release.yml`
  must list it under `changelog.exclude.labels`. Add it by hand to any other PR
  that should stay out of the release notes.

### `release-prod.yml`

Creates the release tag and GitHub Release from the merged PR at a push to the
release branch. Idempotent on re-runs.

- Trigger stays in the caller (`push` on the release branch).
- Secrets: `APP_CLIENT_ID`, `APP_PRIVATE_KEY`.

### `deploy.yml`

Runs a deploy script on a host over SSH, in the caller's environment.

- Inputs: `version`, `environment`, `environment_url`, `script`, `args`.
- Secrets: `VPS_SSH_USER`, `VPS_SSH_HOST`, `VPS_SSH_PRIVATE_KEY`,
  `VPS_SSH_KNOWN_HOSTS` (the host's known_hosts line; no `ssh-keyscan`).
- `version` must match `vX.Y.Z[-dev.N][-rev.DATE]`; `script` must match
  `^[a-z0-9-]+$`; each of `args` must match `^--[a-z-]+$`. All are checked
  before anything is executed remotely.
- The SSH command is `<script> [args]`, with `version` on stdin. The VPS user's
  key is restricted to a gate script that checks the request and runs the
  script through sudo (`docs/ci-access.md` in the infra repository), so the
  command carries no `sudo` and no path.

### `build-images.yml`

Builds and pushes an application's images for one tag, scans them
(`trivy-scan`), then moves the deploy state: a dev tag commits
`apps/staging.yml` in `ops`; a release or `-rev` tag opens a production PR in
`ops`. Only release tags get a GitHub Release (`release-prod.yml`).

- Inputs: `version`, `app` (`app`/`register`), `images` (JSON array of
  `{"name","image","target"}`, one per Dockerfile target, built in parallel),
  `build-args-staging`, `build-args-production` (`KEY=value` lines; the dev or
  release set is used, plus `VITE_BUILD_TAG`).
- Secrets: `APP_CLIENT_ID`, `APP_PRIVATE_KEY`; optional
  `BUILD_SECRET_ARGS_STAGING`/`_PRODUCTION` for build args that come from
  secrets (the caller composes them, e.g. `VITE_API_BASE_URL=${{ secrets.X }}`).
- Caller job permissions: `contents: read`, `packages: write`.
- Tags pushed: `<version>` and `<short-sha>` (production) or
  `<short-sha>-stg` (staging). Layer cache per image and environment.
- `-rev` tags build with `no-cache`, so `apk upgrade` in the Dockerfiles
  fetches current packages; with the cache a rebuild reproduced the previous
  image layer for layer.

### `rebuild-tags.yml`

Creates the weekly `-rev.<date>` lineage tags at the latest release commit and
the latest dev commit, for the lineages that need a rebuild.

- Inputs: `images` (image repositories, space separated), `severity`
  (default `HIGH,CRITICAL`), `max-age-days` (default 28), `force`.
- A lineage is rebuilt when its current image (newest of `<base>` and
  `<base>-rev.*`) has fixable OS-package vulnerabilities at `severity`
  (`trivy --pkg-types os`; locked app dependencies cannot change on a rebuild),
  is at least `max-age-days` old, cannot be scanned, or `force` is set. Without
  `images`, both lineages are rebuilt every time (pre-v3 behaviour).
- Outputs: `prod`, `staging` (empty = no rebuild for that lineage),
  `prod_reason`, `staging_reason`. The decision table is in the step summary.
- Caller job permissions: `contents: read`, `packages: read` (scan).
- Secrets: `APP_CLIENT_ID`, `APP_PRIVATE_KEY`.
- Callers keep the schedule and their own build jobs, skipped when the
  output is empty.

### `lint-workflows.yml`

Lints the caller's workflows: actionlint (correctness, with shellcheck on
every `run:` block) and zizmor (security). Tool versions are pinned here, so
a bump reaches a repository when it moves its pin to the next release.

```yaml
jobs:
  lint:
    permissions:
      contents: read
    uses: tir-lavigny/ci/.github/workflows/lint-workflows.yml@<sha> # vX.Y.Z
```

- Checks: `lint / actionlint` and `lint / zizmor` (with `lint` as the caller
  job name).
- Inputs: `actionlint-ignore` (regular expressions, one per line, for
  findings actionlint gets wrong, e.g. `$/` calls it predates),
  `zizmor-persona` (default `regular`).
- No path filter in the caller: the check takes about 30 seconds, and a
  path-filtered required check stays pending on PRs that do not touch
  `.github/`.
- A finding that must stay is suppressed on its line with
  `# zizmor: ignore[<audit>]` and a comment saying why.

### `review-issue.yml`

Builds the weekly review issue and syncs it through `planning-issue-sync`.

- Inputs: `title`, `production_url`, `staging_url`, `prod`, `staging`,
  `state_key`, `reason` (optional, shown as "Why rebuilt").
- Secrets: `APP_CLIENT_ID`, `APP_PRIVATE_KEY`.
- Call it only when the rebuild builds succeeded; the condition is the
  caller's.

## Composite actions

- `image-changes` — `.dockerignore`-aware change classifier. Inputs `base`,
  `head`; outputs `changed` and `files`. Needs a checkout with
  `fetch-depth: 0`.
- `trivy-scan` — scans a JSON list of `{"name","ref"}` images, fails on
  fixable CRITICAL vulnerabilities and on detected secrets, writes the table
  report to the step summary and syncs secret findings as issues. Inputs
  `version`, `images`, `app-client-id`, `app-private-key`, `sync-issues`;
  output `secret-count`. The scan step allows failure so the issue sync still
  runs, then a final step fails the job.
- `planning-issue-sync` — creates, updates or closes issues by title in the
  configured target repository. Inputs: `client-id`, `private-key`, `label`,
  `issues-file`, plus optional repository, label formatting, assignee and
  `close-missing`.

## Releasing a change

1. Open a PR against `main`. `validate` must pass: it runs this repository's
   own `lint-workflows.yml` (actionlint with shellcheck, zizmor), then YAML and
   `bash -n` on every run block.
2. Merge, then publish the release at the merge commit:

   ```sh
   gh release create vX.Y.Z --target <merge-sha> --title vX.Y.Z --generate-notes
   ```

   Immutable releases are enforced org-wide, so publication locks the tag and
   assets and emits a release attestation. Cut a new version instead of
   editing a release.
3. Bump the pinned SHA in the caller repositories.

## Local checks

```sh
python3 -m pip install pyyaml
python3 .github/scripts/check-run-blocks.py
actionlint .github/workflows/*.yml   # requires shellcheck on PATH
zizmor .
```
