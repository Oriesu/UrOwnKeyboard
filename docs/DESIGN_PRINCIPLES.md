# Product design principles

## User-facing operations, not implementation details

UrOwnKeyboard is a keyboard manager, not an XKB administration tool.
Users manage layouts, profiles and shortcuts through a consistent CLI,
indicator and visual editor. They should not need to understand or manually
edit XKB registries, GSettings, D-Bus, keyd configuration or compositor internals.

This is a project-wide acceptance criterion, not a claim that every existing
backend already satisfies it.

- Install/update/uninstall: detect supported environments, guide required
  permissions, preserve user data, migrate owned resources, and clean up
  installed components. Do not silently overwrite unrelated configuration.
- Create/import/edit: validate, generate, publish and register as appropriate
  for the environment. Avoid duplicate profiles and native source entries.
- Activate: resolve the correct backend, verify the real active source and
  report unsupported combinations without destructive fallbacks.
- Shortcuts: expose the same user-facing configuration across backends;
  implementation-specific limitations must be explained clearly.
- Delete/unpublish: detach verified native references, select a safe fallback
  if necessary, remove owned artifacts, preserve unrelated resources and
  handle partially completed operations safely. Unpublish retains the profile.
- Diagnose/recover: report actionable problems and provide supported repair
  operations; do not make manual system-file edits part of normal workflows.
- CLI, indicator and editor: delegate to shared lifecycle services. Do not
  duplicate ownership, validation, activation or cleanup rules.

Normal operations must not write package-managed XKB files or require root.
Legacy global cleanup is an explicit, backed-up migration, not a normal
publication backend. User authorization for genuinely privileged operations
must remain explicit. Native desktop selectors must remain usable.

Prefer idempotent and recoverable operations, verified ownership, safe failure
and regression tests for partial states, not just successful paths. A feature
is not complete until its lifecycle is usable from supported interfaces
without requiring backend-specific manual steps. Development-only probes
may remain separate and must not be presented as production support.

## Current implementation gaps

Automatic registration, unified editing, cross-desktop lifecycle handling,
diagnostic repair, migration and shortcut compatibility are still incomplete.
Track them against these criteria rather than assuming parity across sessions.
