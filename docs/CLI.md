# Referencia de comandos (CLI)

> **Rama de transición no invasiva:** las escrituras en el árbol XKB de sistema están bloqueadas. En GNOME Wayland, importar conserva el perfil local; solo se puede reutilizar un registro UOK existente que coincida con el perfil. La limpieza de registros heredados es únicamente de diagnóstico (`--dry-run`) hasta disponer de una migración segura. No ejecutar el script de recuperación antiguo. Esta rama no certifica compatibilidad Wayland.


La utilidad instalada es `uok` (también puedes ejecutar `python3 ./uok` desde el repositorio). Usa `uok --help` o `uok <comando> -h` para consultar la sintaxis exacta de tu versión.

## Comandos disponibles

| Comando | Efecto |
| --- | --- |
| `uok list` | Lista las fuentes de sistema detectadas y los perfiles propios; marca el perfil registrado como actual. |
| `uok import --name N --xkb R [--keyd K]` | Copia un archivo XKB a `~/.xkb/symbols/`, valida su compilación, guarda el perfil y opcionalmente copia una configuración keyd. |
| `uok activate ID` | Activa el perfil indicado o una fuente de sistema XKB detectada. Admite ID/nombre; para fuentes del sistema también puede admitir índice o etiqueta. |
| `uok delete ID` | Elimina un perfil local cuando no requiere limpiar recursos globales ni referencias GNOME heredadas. Si existen, bloquea el borrado y conserva el perfil. |
| `uok current` | Muestra el JSON del perfil o fuente registrados como activos por UOK. |
| `uok show-keyd` | Muestra el contenido del `keyd.conf` asociado al perfil registrado, si existe. |
| `uok restore` | Vuelve a aplicar el perfil UOK guardado; sin perfil propio, intenta desactivar los remapeos keyd. **No reconstruye automáticamente los ajustes previos del escritorio.** |
| `uok editor` | Abre el editor visual GTK en una sesión gráfica. |
| `uok cleanup-wayland --dry-run` | Diagnostica registros XKB UOK huérfanos/antiguos. La ejecución destructiva está bloqueada en esta rama. |
| `uok doctor [--system-only] [--no-fail] [--repair] [-y]` | Diagnostica el registro XKB, compilación, sesión, GNOME, IBus y keyd. |

Alias implementados: `cleanup-orphans` para `cleanup-wayland`, y `open-editor`, `visual-editor`, `layout-editor` para `editor`.

**Comandos ya no disponibles:** `current-keyd` (usa `show-keyd`) y `show` (usa `current` y `show-keyd`).

## Crear y activar un perfil

```bash
uok import --name "Mi teclado" --xkb ./mi_teclado.xkb
uok list
uok activate mi_teclado
uok current
```

Si el nombre ya corresponde a otro archivo, UOK puede generar un ID con sufijo numérico. Si detecta una configuración idéntica, informa de que ya existe sin importarla otra vez. **Utiliza el ID devuelto por `uok list`**; no asumas que el nombre visible y el ID son iguales.

Para remapeos físicos opcionales:

```bash
uok import --name "Mi teclado" --xkb ./mi_teclado.xkb --keyd ./atajos.keyd.conf
uok activate mi_teclado
uok show-keyd
```

El archivo XKB debe compilar; si falla la validación, la importación se cancela. Si falla `keyd` durante la activación, XKB puede quedar aplicado **sin** los remapeos deseados, y el comando emite una advertencia.

## Fuentes normales del sistema

```bash
uok list
uok activate es
```

Solo se pueden activar fuentes **XKB** desde la CLI; las fuentes IBus no XKB pueden mostrarse pero su activación no está implementada en esta ruta. Al activar una fuente normal, UOK intenta neutralizar `keyd`.

## GNOME Wayland

Al importar un perfil personalizado en GNOME Wayland, UOK conserva los datos locales. Solo reutiliza un registro global UOK existente que coincida con el contenido del perfil. No instala ni modifica el registro XKB del sistema.

```bash
uok list
uok activate mi_teclado
uok cleanup-wayland --dry-run
```

Cerrar sesión no habilita la instalación de nuevos layouts globales en esta rama. Los intentos de sincronizar Xwayland para registros existentes siguen siendo de mejor esfuerzo.

## Limpieza de duplicados y perfiles antiguos

```bash
uok cleanup-wayland --dry-run
```

Revisa las rutas e IDs propuestos. La ejecución destructiva está bloqueada, incluso con `-y`.

## Diagnóstico

```bash
uok doctor
uok doctor --system-only
```

- `--system-only`: examina el registro y la compilación XKB sin el diagnóstico de sesión.
- `--no-fail`: imprime los problemas detectados sin devolver un código de error.
- `--repair`: deshabilitado temporalmente; termina sin modificar el sistema.
- `--yes`: no habilita las operaciones bloqueadas.

Antes de cualquier reparación automática, realiza una copia de tus modificaciones del registro XKB y consulta [operaciones](OPERATIONS.md).
