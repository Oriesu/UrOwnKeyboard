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
