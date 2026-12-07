# Experimental user XKB backend

User scope, no sudo, no writes to the distribution's XKB files, no changes to GNOME source settings.
The existing profile store is unchanged in this first iteration.

```bash
uok import --name "Test UOK" --xkb ./test-symbols
uok publish test_uok
xkbcli compile-keymap --layout uok_test_uok
xkbcli list
```

Check whether the layout appears in the native GNOME keyboard settings, add it manually, switch to it, test native Wayland and XWayland applications, log out/in, and check persistence. Remove the source using GNOME Settings before running `uok unpublish test_uok`. This is experimental and not a supported release. Keep another keyboard source available.

The backend validates in a temporary directory, publishes a namespaced symbols file and an XML registry for libxkbregistry, then compiles again using the default search paths. It refuses to modify a pre-existing non-UOK XML registry, files with changed hashes, symlink destinations, or known global collisions. An XDG_CONFIG_HOME outside HOME is rejected in this initial version. Individual replacements are atomic, ordinary failure is rolled back; process crashes may leave an inconsistent pair, and mismatches are refused. No migration of old UOK installations is provided. Existing X11 handling is unchanged; native X11 does not use this publication method.

References:
- https://xkbcommon.org/doc/1.5.0/md_doc_user_configuration.html
- https://xkbcommon.org/doc/current/custom-configuration.html

No compositor compatibility claim follows from compilation or listing alone.
