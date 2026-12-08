# Prototipo experimental de atajos Control

Esta primera prueba convierte únicamente las posiciones físicas QWERTY Z, X, C y V cuando se pulsa Control. Mantiene los cuatro símbolos originales de cada tecla y añade dos niveles de atajos. Con Control+Shift conserva ambos modificadores. AltGr tiene prioridad. No es una conversión completa de keyd ni una implementación del menú de atajos.

Requiere libxkbcommon y xkbcli 1.13 o posteriores. Las reglas se extienden mediante `evdev.post`, sin editar `evdev`.

Desde el repositorio:

```bash
python3 -m unittest discover -s tests -p test_ctrl_shortcuts.py -v

PROBE="$(mktemp -d)/xkb"
python3 experiments/ctrl_shortcuts.py "$HOME/.xkb/symbols/dvorak_esprog" --output "$PROBE"
xkbcli compile-keymap --include "$PROBE" --include-defaults --layout uok_ctrl_probe > "$PROBE/keymap.xkb" && echo "Compilación OK"
grep -A 8 'key <AB03>' "$PROBE/keymap.xkb"
```

El directorio temporal contiene exclusivamente los archivos del experimento. No se publica una fuente en GNOME, no se activa keyd, no se cambia GSettings y no se modifica el perfil original. No copiar estos archivos a las rutas de configuración activas todavía: falta integrar los tipos y reglas auxiliares en el backend de publicación, con control de propiedad y retirada segura.

Los tests reales compilan el mapa e inspeccionan los keysyms y modificadores consumidos con libxkbcommon, incluyendo la combinación de varias distribuciones. La compilación no demuestra el funcionamiento de los atajos en aplicaciones GTK, Qt, Chromium o Mutter. También queda pendiente validar Caps Lock y las combinaciones con otros modificadores, que no forman parte del objetivo inicial.

Referencias:
- https://xkbcommon.org/doc/current/rule-file-format.html
- https://xkbcommon.org/doc/current/keymap-text-format-v1-v2.html

## Publicación explícita de la variante en GNOME

Después de superar las pruebas aisladas (libxkbcommon 1.13+):

```bash
python3 uok create-shortcut-probe dvorak_esprog
python3 uok publish ctrl_probe
python3 uok list
xkbcli compile-keymap --layout uok_ctrl_probe >/dev/null
xkbcli list | grep -A 8 -B 3 uok_ctrl_probe
```

La variante se llama **Dvorak esprog (Ctrl probe)**. Añádela desde Otros en los ajustes nativos, cierra sesión y vuelve a entrar si GNOME Shell no la muestra. Conserva las fuentes normales y comprueba Ctrl+Z/X/C/V en posiciones físicas QWERTY, Shift, AltGr y el cambio a las fuentes originales. No se aplica keyd ni se escribe GSettings durante creación y publicación.

Se publican símbolos, tipos, reglas auxiliares y el registro XML de UOK. Si ya existe un archivo evdev.post de usuario o un tipo con el nombre del prototipo y no corresponde a una publicación intacta del prototipo, UOK rechaza la operación. No modifica archivos ajenos ni usa sudo. Comprueba la compilación simple y en un mapa es,probe,de; no certifica el comportamiento de las aplicaciones. Solo se permite una variante experimental a la vez. La activación desde CLI sigue bloqueada para el prototipo.

Para retirarla, cambia a una fuente nativa y elimina la variante desde los ajustes de GNOME. Después:

```bash
python3 uok unpublish ctrl_probe
python3 uok delete ctrl_probe
```

No borres manualmente los tipos o reglas auxiliares; se verifican antes de retirar. Un fallo ordinario intenta revertir las escrituras; una interrupción abrupta puede dejar residuos y requiere diagnóstico. El perfil original no cambia.
