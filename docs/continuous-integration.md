# Continuous Integration

The workflows that run on this repository, and the GitHub settings they and
its merges depend on.

<!-- toc -->
**On this page**

- [Workflows](#workflows)
- [GitHub Config](#github-config)
<!-- tocstop -->

## Workflows

Each workflow in `.github/workflows/` runs a `ci-*` task or a shared workflow
from `iglootools/common`. Every one but `renovate-mise-lock` can also be run by
hand with `gh workflow run <file> --ref <branch>`.

| Workflow | Runs on | What it runs |
|---|---|---|
| `preflight.yml` | every pull request, pushes to `main`, every tag | job `preflight`: `mise run ci-preflight` (every lint and test, after installing graphviz and exiftool); job `build`: `mise run ci-build` (build, then `build-verify`) |
| `check-links.yml` | weekly, Monday 18:00 UTC | the shared link checker over the documentation; it files an issue with what it finds |
| `uv-dependency-submission.yml` | pushes to `main` that change `uv.lock`, and weekly | submits `uv.lock` to GitHub's dependency graph, which does not parse it, so Dependabot alerts see the Python dependencies |
| `renovate-mise-lock.yml` | pushes to `renovate/**` branches | regenerates `mise.lock` and `uv.lock` on a Renovate branch and pushes them |
| `release.yml` | dispatched by hand | the shared release workflow: bumps the version from the conventional commits with the [github-tag](https://github.com/marketplace/actions/github-tag) action, pushes the `v*` tag and creates the GitHub release |
| `publish.yml` | `release.yml` completing, a pushed `v*` tag, or dispatched with a tag | checks out the release tag, `mise run ci-build`, then publishes to PyPI with [pypa/gh-action-pypi-publish](https://github.com/pypa/gh-action-pypi-publish) |
| `publish-test.yml` | dispatched by hand | `mise run ci-build` under a throwaway `<last release>.dev<timestamp>` version, then publishes to Test PyPI |
| `demo.yml` | `release.yml` completing, a pushed `v*` tag, or dispatched | the shared demo workflow: `mise run ci-demo-record`, keeping the cast as the `demo-recording` artifact |

The `main` ruleset requires the `preflight` and `build` jobs to pass before a
pull request merges ([GitHub Config](#github-config)).

How to cut a release with them, and re-run one, is in
[Releasing and Publishing › Release a Version](releasing-and-publishing.md#release-a-version).

## GitHub Config

- **Protect `main` and the release tags with rulesets.** Configured as the
  shared
  [repository conventions](https://github.com/iglootools/common/blob/main/guidelines/project-setup/repository.md#protect-the-default-branch-and-release-tags)
  describe: `main` cannot be deleted or force-pushed, changes go through a pull
  request merged with a merge commit, and the `preflight` and `build` checks
  must pass first; `v*` tags cannot be deleted or moved, so a published version
  keeps pointing at the commit it was built from.

  ```bash
  gh api --method POST repos/iglootools/photree/rulesets --input - <<'JSON'
  {
    "name": "main",
    "target": "branch",
    "enforcement": "active",
    "conditions": { "ref_name": { "include": ["~DEFAULT_BRANCH"], "exclude": [] } },
    "rules": [
      { "type": "deletion" },
      { "type": "non_fast_forward" },
      { "type": "pull_request", "parameters": {
          "required_approving_review_count": 0,
          "dismiss_stale_reviews_on_push": false,
          "require_code_owner_review": false,
          "require_last_push_approval": false,
          "required_review_thread_resolution": false,
          "allowed_merge_methods": ["merge"] } },
      { "type": "required_status_checks", "parameters": {
          "strict_required_status_checks_policy": false,
          "do_not_enforce_on_create": false,
          "required_status_checks": [
            { "context": "preflight", "integration_id": 15368 },
            { "context": "build", "integration_id": 15368 }] } }
    ]
  }
  JSON

  gh api --method POST repos/iglootools/photree/rulesets --input - <<'JSON'
  {
    "name": "release tags",
    "target": "tag",
    "enforcement": "active",
    "conditions": { "ref_name": { "include": ["refs/tags/v*"], "exclude": [] } },
    "rules": [{ "type": "deletion" }, { "type": "update" }]
  }
  JSON
  ```

  To change an existing ruleset, `PUT` the same payload to
  `repos/iglootools/photree/rulesets/<id>` (ids from
  `gh api repos/iglootools/photree/rulesets`). Verify what GitHub actually
  enforces — an `active` ruleset with an empty `include` list protects nothing
  and looks enabled all the same:

  ```bash
  gh api repos/iglootools/photree/rules/branches/main -q '[.[].type]'
  # expect: ["deletion","non_fast_forward","pull_request","required_status_checks"]
  ```

  `preflight` and `build` must keep running on every pull request (no `paths`
  filter on their workflow), or a pull request they skip can never be merged.

- **Keep the dependency graph on.** Dependabot security updates (below) read it
  to find vulnerable dependencies. GitHub enables it on every public repository
  and offers no switch to turn it off there, so there is nothing to apply while
  the repository stays public; on a private one, enable it under Settings >
  Advanced Security. Verify that GitHub can export it:

    ```bash
    gh api repos/iglootools/photree/dependency-graph/sbom -q '.sbom.name'
    # expect: com.github.iglootools/photree   (a 404 means the graph is off)
    ```

- **The `pypi` and `testpypi` environments**, which the publish workflows run in
  and the PyPI trusted publishers name, are release configuration: they are
  recorded, with the publisher settings that must match them, in
  [Releasing and Publishing › PyPI Config](releasing-and-publishing.md#pypi-config).

- **Enable Dependabot security updates.** These are *repository settings*, and
  [.github/dependabot.yml](../.github/dependabot.yml) cannot switch them on —
  that file only shapes the resulting PRs and restricts Dependabot to the
  security half (`open-pull-requests-limit: 0`, because Renovate owns routine
  version updates and delays them 14 days). A repo with the file committed and
  these settings off looks configured while watching nothing:

    ```bash
    gh api -X PUT repos/iglootools/photree/vulnerability-alerts
    gh api -X PUT repos/iglootools/photree/automated-security-fixes
    ```

  Both are required, and they are separate switches: `vulnerability-alerts` is
  what notices a vulnerable dependency, `automated-security-fixes` is what opens
  the fix PR. Alerts alone give a Security tab entry and no PR — the easy state
  to land in by accident, since alerts are the more discoverable of the two.

  Each `PUT` returns `204 No Content` and prints nothing, so verify rather than
  assume:

    ```bash
    gh api repos/iglootools/photree/vulnerability-alerts -i | head -1   # expect HTTP/2.0 204
    gh api repos/iglootools/photree/automated-security-fixes            # expect "enabled": true
    ```

  A `404` from the first is the disabled state, not a missing endpoint. Undo
  with the same two URLs and `-X DELETE`. Needs admin on the repository; the
  dependency graph is a prerequisite and is on by default for public
  repositories.

- **Give Renovate access.** Added the
  [iglootools](https://github.com/iglootools) org to
  [developer.mend.io](https://developer.mend.io/), which is what lets Renovate
  open its pull requests here.
