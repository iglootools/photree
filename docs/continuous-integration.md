# Continuous Integration

The workflows that run on this repository, and the GitHub settings they and
its merges depend on.

<!-- toc -->
**On this page**

- [Workflows](#workflows)
- [GitHub Config](#github-config)
<!-- tocstop -->

## Workflows

Each workflow in `.github/workflows/` runs a command of `iglootools` or a shared
workflow from `iglootools/common`. Every one but `renovate-mise-lock` can also
be run by hand with `gh workflow run <file> --ref <branch>`.

| Workflow | Runs on | What it runs |
|---|---|---|
| `preflight.yml` | every pull request, pushes to `main`, every tag | job `preflight`: `iglootools repo checks preflight` (every lint and test, after installing graphviz and exiftool); job `build`: `iglootools repo python build`, which verifies the version of the wheel |
| `test-macos.yml` | weekly, Tuesday 06:00 UTC | job `test`: `iglootools repo checks test`, every test on macOS, those of `sips` and the [weekly ones](guidelines/testing.md#mark-as-weekly-what-a-pull-request-should-not-wait-for) included; no merge waits on it |
| `test-wsl2.yml` | weekly, Wednesday 06:00 UTC | job `test-wsl2`: every test in a WSL2 distribution on Windows, then those of albums and galleries on a Windows drive; no merge waits on it |
| `retry-scheduled-workflows.yml` | every 3 hours | the shared retry workflow, which runs the weekly `test-macos.yml` again if GitHub had no Mac for it |
| `check-links.yml` | weekly, Monday 18:00 UTC | the shared link checker over the documentation; it files an issue with what it finds |
| `uv-dependency-submission.yml` | pushes to `main` that change `uv.lock`, and weekly | submits `uv.lock` to GitHub's dependency graph, which does not parse it, so Dependabot alerts see the Python dependencies |
| `renovate-mise-lock.yml` | pushes to `renovate/**` branches | regenerates `mise.lock` and `uv.lock` on a Renovate branch and pushes them |
| `release.yml` | dispatched by hand | the shared release workflow: bumps the version from the conventional commits with the [github-tag](https://github.com/marketplace/actions/github-tag) action, pushes the `v*` tag and creates the GitHub release |
| `publish.yml` | `release.yml` completing, a pushed `v*` tag, or dispatched with a tag | checks out the release tag, `iglootools repo python build`, then publishes to PyPI with [pypa/gh-action-pypi-publish](https://github.com/pypa/gh-action-pypi-publish) |
| `publish-test.yml` | dispatched by hand | `iglootools repo python build` under a throwaway `<last release>.dev<timestamp>` version, then publishes to Test PyPI |
| `demo.yml` | `release.yml` completing, a pushed `v*` tag, or dispatched | the shared demo workflow: `iglootools repo demo record`, keeping the cast as the `demo-recording` artifact |

The `main` ruleset requires the `preflight` and `build` jobs to pass before a
pull request merges ([GitHub Config](#github-config)).

How to cut a release with them, and re-run one, is in
[Releasing and Publishing › Release a Version](releasing-and-publishing.md#release-a-version).

## GitHub Config

The settings every iglootools repository shares, explained in
[repository.md](https://github.com/iglootools/common/blob/main/guidelines/project-setup/repository.md#apply-the-shared-github-settings-with-iglootools):

    uv run --no-sync iglootools repo github-settings apply -n   # what differs
    uv run --no-sync iglootools repo github-settings apply      # set it

The project's own:

- **The `pypi` and `testpypi` environments**, which the publish workflows run in
  and the PyPI trusted publishers name, are release configuration: they are
  recorded, with the publisher settings that must match them, in
  [Releasing and Publishing › PyPI Config](releasing-and-publishing.md#pypi-config).

- **Give Renovate access.** Added the
  [iglootools](https://github.com/iglootools) org to
  [developer.mend.io](https://developer.mend.io/), which is what lets Renovate
  open its pull requests here.
