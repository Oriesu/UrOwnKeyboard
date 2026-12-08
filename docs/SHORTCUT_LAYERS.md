# Generador experimental de capas de atajos

Este segundo experimento es independiente de `ctrl_probe`. No altera ningún perfil, archivo XKB del usuario ni fuente GNOME activa. Requiere libxkbcommon y xkbcli 1.13+.

```bash
LAYER_PROBE="$(mktemp -d)/xkb"
python3 -m uok_backends.shortcut_layers ~/.xkb/symbols/dvorak_esprog \
  --output "$LAYER_PROBE" --reference qwerty
```

Referencias disponibles: qwerty (us), qwertz (de), azerty (fr), obtenidas del mapa XKB real. Capas: ctrl, alt, super, ctrl_alt, con y sin Shift. AltGr tiene prioridad; combinaciones con Super y otros modificadores no configuradas conservan el símbolo base. Caps Lock no cambia el símbolo de referencia del atajo. El motor lee los símbolos y modificadores consumidos del mapa original, y comprueba los 64 estados de cada tecla transformada en un mapa simple y uno mixto es,probe,de. Las teclas heredadas sin declaración explícita, funciones, navegación y modificadores físicos se conservan; no se transforman. Se admiten declaraciones simples de uno a cuatro símbolos y como máximo ocho símbolos diferentes por tecla generada. Si una combinación no se puede reproducir, la generación falla antes de escribir en el destino.

Ejemplo de excepciones (archivo JSON): 

```json
{
  "ctrl": {"AB03": ["c", "C"], "AB02": null},
  "alt": {"AC01": ["a", "A"]},
  "ctrl_alt": {"AD05": ["t", "T"]}
}
```

`null` deshabilita la transformación para esa tecla/capa. Añade `--overrides /ruta/atajos.json` para usarlo. Para limitar capas: `--layers ctrl alt`.

```bash
python3 -m unittest discover -s tests -p test_shortcut_layers.py -v
```

No publicar manualmente estos archivos ni reemplazar el evdev.post del primer prototipo. El siguiente paso es integrar la configuración general con la publicación segura y, después, probar atajos reales de GNOME, GTK, Qt, Chromium y XWayland. Las capas representan símbolos con modificadores conservados, no macros ni acciones arbitrarias del escritorio. El selector/editor gráfico todavía no está integrado.
