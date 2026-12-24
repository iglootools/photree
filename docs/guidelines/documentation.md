# Updating the Documentation

Which documents each kind of change updates. Read it before calling any change
done.

| Change | Update |
|---|---|
| CLI command, option or help text | `mise run clidocs` (cli-reference.md); usage.md for the workflow; features.md and the README summary for a new capability |
| Config field, default or validation rule | the field's `metadata` in config/protocol.py, then `mise run configdocs` (config-reference.md's field tables; the prose around them, such as the Errors table, by hand), config-examples/config.toml, usage.md "Configuration" |
| Concept, entity, invariant, naming convention or ID format | domain.md |
| On-disk layout, `.photree/*.yaml` format, refresh/import/export algorithm, external command invoked | internals.md |
| New package or import edge | the contracts and architecture.md "Layering"; `mise run depgraph` |
| System requirement (exiftool, sips, …) | installation.md (the probe itself goes in `photree check system`) |
| mise task | building-and-testing.md |
| CI workflow | continuous-integration.md "Workflows" |
| Toolchain, editor or Claude Code setup | setup-development-environment.md |
| Release or publish pipeline, trusted publisher | releasing-and-publishing.md |
| GitHub repository setting | continuous-integration.md "GitHub Config" |
| Major release | new scenarios in demo/demo.sh (see [releasing-and-publishing.md › Release a Version](../releasing-and-publishing.md#release-a-version)) |
| Renaming or moving a document | every file that points at it, as [layout.md › Write the documents the project's shape calls for, one name per role](https://github.com/iglootools/common/blob/main/guidelines/documentation/layout.md#write-the-documents-the-projects-shape-calls-for-one-name-per-role) lists |
