# Experimental user XKB backend

User scope, no sudo, no writes to the distribution's XKB files. On GNOME Shell 50, creation publishes and attempts to register the owned source in the native selector without selecting it. Bridge v6 refreshes both cached XKB catalogues before registration; failures keep the publication and report the incomplete registration.

```bash
uok import --name "Test UOK" --xkb ./test-symbols
xkbcli compile-keymap --layout uok_test_uok
xkbcli list
```

Import automatically publishes the user layout. Select it from the UOK indicator or use `uok activate test_uok` in GNOME Wayland with the bridge enabled. Check native Wayland and XWayland applications, log out/in, and check persistence. Keep another keyboard source available. Explicit `uok publish` remains useful to recover older local profiles. This is a development branch; other desktop activation paths are not certified.

The backend validates in a temporary directory, publishes a namespaced symbols file and an XML registry for libxkbregistry, then compiles again using the default search paths. It refuses to modify a pre-existing non-UOK XML registry, files with changed hashes, symlink destinations, or known global collisions. An XDG_CONFIG_HOME outside HOME is rejected in this initial version. Individual replacements are atomic, ordinary failure is rolled back; process crashes may leave an inconsistent pair, and mismatches are refused. No migration of old UOK installations is provided. Existing X11 handling is unchanged; native X11 does not use this publication method.

References:
- https://xkbcommon.org/doc/1.5.0/md_doc_user_configuration.html
- https://xkbcommon.org/doc/current/custom-configuration.html

No compositor compatibility claim follows from compilation or listing alone.
