# ci

Shared GitHub Actions for Tir Lavigny. Consumed by
[`tir-lavigny`](https://github.com/tir-lavigny/tir-lavigny) and
[`register-app`](https://github.com/tir-lavigny/register-app).

The repository holds no secrets. Every workflow runs in the caller's context:
`github.repository`, environments, branch protection and secrets are the
caller's. These files run with app deploy tokens and VPS credentials, so
changes here are deploy-critical and reviewed like production code.

## Pinning

Callers pin the full commit SHA of a release commit and add the version as a
comment for humans:

```yaml
uses: tir-lavigny/ci/.github/workflows/dev-tag.yml@3f9c1e5d8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c3d # v1.0.0
```

Rules:

- Never use `@v1` or a branch. A tag can be re-pointed; a SHA cannot.
- Version tags are immutable (repository ruleset). Releasing a change means a
  new tag, never moving an old one.
- Dependabot updates the pinned SHA in caller repositories.

## App token permissions

Tokens that push tags request `contents: write` **and** `workflows: write`.
GitHub rejects an app token creating a tag at a commit whose workflow files
differ from the current default branch: `refusing to allow a GitHub App to
create or update workflow ... without workflows permission`. That is the
normal case for a rev tag built from an old release commit, so tightening the
token to contents-only breaks the weekly rebuild.

## Workflows

### `dev-tag.yml`

Tags the caller repo with the next `vX.Y.Z-dev.N` when a commit range contains
image-relevant changes.

| Input | Type | Default | Meaning |
| --- | --- | --- | --- |
| `force` | boolean | `false` | Tag even without image-relevant changes |
| `ref` | string | `""` | Commit to tag; defaults to the caller ref. `workflow_run` callers pass the tested head SHA |

Secrets: `APP_CLIENT_ID`, `APP_PRIVATE_KEY` (GitHub App with contents and
workflows write).

Caller job: `permissions: contents: read`.

Called after CI succeeds:

```yaml
jobs:
  dev-tag:
    needs: [tests, lint]
    permissions:
      contents: read
    uses: tir-lavigny/ci/.github/workflows/dev-tag.yml@<sha> # vX.Y.Z
    secrets:
      APP_CLIENT_ID: ${{ secrets.APP_CLIENT_ID }}
      APP_PRIVATE_KEY: ${{ secrets.APP_PRIVATE_KEY }}
```

Manual runs use a small trigger workflow in the caller that passes
`force: true`, because a reusable workflow cannot own a `workflow_dispatch`
trigger of its own.

### `release-pr.yml`

Computes the next release version from the last release tag, renames the
`main` -> `prod` PR to `New Release vX.Y.Z - #<bump>` and comments the
computation. Job name is `Compute release version`; it is the required status
check on the `prod` branch.

Trigger in the caller: `pull_request` with `types: [opened, edited, synchronize]`.

Secrets: `APP_CLIENT_ID`, `APP_PRIVATE_KEY` (contents read, pull requests
write).

Caller job: `permissions: contents: read` and `pull-requests: write`.

```yaml
jobs:
  release-version:
    name: Compute release version
    uses: tir-lavigny/ci/.github/workflows/release-pr.yml@<sha> # vX.Y.Z
    secrets:
      APP_CLIENT_ID: ${{ secrets.APP_CLIENT_ID }}
      APP_PRIVATE_KEY: ${{ secrets.APP_PRIVATE_KEY }}
```

### `release-prod.yml`

On a push to `prod`, creates the release tag and GitHub Release from the
merged PR. Idempotent on re-runs.

Trigger in the caller: `push` on `branches: [prod]`.

Secrets: `APP_CLIENT_ID`, `APP_PRIVATE_KEY` (contents, workflows and pull
requests write).

```yaml
jobs:
  release:
    name: Tag and release
    uses: tir-lavigny/ci/.github/workflows/release-prod.yml@<sha> # vX.Y.Z
    secrets:
      APP_CLIENT_ID: ${{ secrets.APP_CLIENT_ID }}
      APP_PRIVATE_KEY: ${{ secrets.APP_PRIVATE_KEY }}
```

### `deploy.yml`

Runs a deploy script on the VPS over SSH, in the caller's environment (so
environment protection rules and deployment records stay on the caller repo).

Inputs: `version`, `environment`, `environment_url`, `script`, `args`.

Secrets: `VPS_SSH_USER`, `VPS_SSH_HOST`, `VPS_SSH_PRIVATE_KEY`.

The version is validated against `vX.Y.Z[-dev.N][-rev.DATE]` before anything
touches the VPS, and the script name must match `^[a-z0-9-]+$`.

```yaml
jobs:
  deploy-staging:
    needs: docker
    if: needs.docker.outputs.is_dev == 'true'
    permissions:
      contents: read
    uses: tir-lavigny/ci/.github/workflows/deploy.yml@<sha> # vX.Y.Z
    with:
      version: ${{ needs.docker.outputs.version }}
      environment: staging
      environment_url: https://staging.example.tir-lavigny.ch
      script: tir-lavigny-deploy-staging
    secrets:
      VPS_SSH_USER: ${{ secrets.VPS_SSH_USER }}
      VPS_SSH_HOST: ${{ secrets.VPS_SSH_HOST }}
      VPS_SSH_PRIVATE_KEY: ${{ secrets.VPS_SSH_PRIVATE_KEY }}
```

Production adds `args: --allow-rev` (and `--register` for the register app).
Concurrency stays in the caller; do not declare the same group inside the
called workflow.

### `rebuild-tags.yml`

Creates the weekly `-rev.<date>` lineage tags at the latest release commit and
at the latest dev commit. Callers keep their own `schedule` and
`workflow_dispatch` triggers and their build jobs; this workflow only does the
tag computation and push.

Outputs: `prod`, `staging` (empty when no dev tag exists).

Secrets: `APP_CLIENT_ID`, `APP_PRIVATE_KEY` (contents and workflows write).

```yaml
jobs:
  rebuild-tags:
    permissions:
      contents: read
    uses: tir-lavigny/ci/.github/workflows/rebuild-tags.yml@<sha> # vX.Y.Z
    secrets:
      APP_CLIENT_ID: ${{ secrets.APP_CLIENT_ID }}
      APP_PRIVATE_KEY: ${{ secrets.APP_PRIVATE_KEY }}
```

### `review-issue.yml`

Builds the `[rev]` review issue payload and syncs it into
`tir-lavigny/planning` through the `planning-issue-sync` action.

Inputs: `title`, `production_url`, `staging_url`, `prod`, `staging`.

Secrets: `APP_CLIENT_ID`, `APP_PRIVATE_KEY`.

Run it only when both rebuild builds succeeded; the caller owns that
condition.

## Composite actions

### `image-changes`

Wraps the `.dockerignore`-aware change classifier. Requires a checkout with
full history (`fetch-depth: 0`), because it resolves both refs with `git`.

```yaml
- uses: actions/checkout@<sha> # v7
  with:
    fetch-depth: 0
    persist-credentials: false
- id: filter
  uses: tir-lavigny/ci/.github/actions/image-changes@<sha> # vX.Y.Z
  with:
    base: ${{ github.event.pull_request.base.sha }}
    head: ${{ github.event.pull_request.head.sha }}
- run: echo "changed=${{ steps.filter.outputs.changed }}"
```

Outputs: `changed` (`true`/`false`), `files` (newline-separated).

### `trivy-scan`

Scans the published images, fails on fixable CRITICAL vulnerabilities and on
detected secrets, writes the table report to the step summary, and syncs
secret findings as `security-secret` issues in `tir-lavigny/planning`.

Inputs: `version`, `images` (JSON array of `{"name","ref"}`),
`app-client-id`, `app-private-key`, `sync-issues` (default `true`).

Output: `secret-count`.

```yaml
- name: Scan images
  uses: tir-lavigny/ci/.github/actions/trivy-scan@<sha> # vX.Y.Z
  with:
    version: ${{ steps.env.outputs.version }}
    images: |
      [
        {"name":"app","ref":"ghcr.io/example/app:${{ steps.env.outputs.version }}"}
      ]
    app-client-id: ${{ secrets.APP_CLIENT_ID }}
    app-private-key: ${{ secrets.APP_PRIVATE_KEY }}
```

The scan step uses `continue-on-error` so the issue sync still runs after a
gate failure; a final step fails the job. Net effect matches the inline
implementation it replaces.

### `planning-issue-sync`

Creates, updates or closes issues in `tir-lavigny/planning` by title. Moved
here from `tir-lavigny` so both apps share one implementation.

## Releasing a change

1. Open a PR against `main`. `validate` must pass (actionlint with
   shellcheck, zizmor, YAML and `bash -n` on every run block).
2. Merge, then publish the release from the merge commit:

   ```sh
   gh release create vX.Y.Z --target <merge-sha> --title vX.Y.Z --generate-notes
   ```

   Immutable releases are enforced org-wide, so publication locks the tag and
   assets and emits a release attestation. Editing a release after this point
   is not possible; cut a new version instead.
3. Bump the pinned SHA in each caller repo (Dependabot or a one-line PR).

## Local checks

```sh
python3 -m pip install pyyaml
python3 .github/scripts/check-run-blocks.py
actionlint .github/workflows/*.yml   # requires shellcheck on PATH
zizmor .
```
