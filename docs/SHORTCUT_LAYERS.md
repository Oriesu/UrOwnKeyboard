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

No publicar manualmente estos archivos ni reemplazar el evdev.post del primer prototipo. Para publicar la variante usa la CLI indicada más abajo y después prueba los atajos reales de GNOME, GTK, Qt, Chromium y XWayland. Las capas representan símbolos con modificadores conservados, no macros ni acciones arbitrarias del escritorio. El selector/editor gráfico todavía no está integrado.

## Publicar una variante configurable

```bash
python3 uok create-layer-probe dvorak_esprog --reference qwerty
python3 uok publish layers_probe
python3 uok list
```

El nuevo perfil se denomina **Dvorak esprog (Shortcut layers)** y la fuente es `uok_layers_probe`. Se pueden utilizar `--layers ctrl alt super ctrl_alt` y `--overrides /ruta/atajos.json` al crear el perfil. La configuración se guarda en el perfil y la publicación vuelve a generar y validar las tablas. El original y el prototipo Control no se modifican. Ambos prototipos pueden estar publicados; el archivo evdev.post compartido se reconstruye únicamente a partir de entradas verificadas. Si se detectan reglas de terceros o cambios en los tipos, se rechaza la operación.

Añade la fuente desde Otros en los ajustes de GNOME. Para la prueba inicial conserva hasta cuatro fuentes configuradas a la vez (puedes retirar Ctrl probe del selector sin despublicarlo). Cierra sesión y entra de nuevo. Prueba los atajos y las distribuciones nativas. La compilación no garantiza la interpretación de todos los atajos por GNOME o las aplicaciones.

Para retirar el perfil, quita primero la fuente de GNOME y ejecuta `python3 uok unpublish layers_probe` y `python3 uok delete layers_probe`. Las reglas del prototipo Control se conservan si sigue publicado.

## GNOME Wayland: native source activation

UOK no longer forces XWayland maps, changes GNOME current/MRU preferences, or applies keyd as a side effect of native source switching. It does not activate a saved layout at startup. The optional source bridge exports two narrow session D-Bus methods: GetCurrent and Activate(type, id). The Shell manager selects the exact existing source; the CLI then checks the reported active source. No polling of old request files or Shell Eval is used. If the bridge is not enabled, use the native menu; UOK does not fake activation.

On GNOME 50 the extension is installed but must be enabled explicitly after logout/login if needed:

```bash
gnome-extensions enable input-source-bridge@urownkeyboard
uok activate de
uok current
```

Check Super+Space, GNOME menu and UOK in both directions. A profile must be published and added in GNOME Settings before UOK can select it. Native selection does not apply associated keyd remaps. The new bridge is not yet validated on a live GNOME 50 session.
