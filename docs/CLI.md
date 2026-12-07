# Referencia de comandos (CLI)

> **Experimental user XKB backend:** `uok publish ID` publishes a compiled profile under `$XDG_CONFIG_HOME/xkb` (default `~/.config/xkb`). Select it manually in GNOME Settings if it appears. `uok unpublish ID` requires removing the source in GNOME Settings first. No automatic activation or global XKB writes. A pre-existing registry not exclusively owned by UOK is refused.

> **Rama de desarrollo no invasiva:** UOK no escribe en el árbol XKB de sistema. En GNOME Wayland, los perfiles nuevos se guardan localmente; su activación personalizada está pendiente del backend XKB de usuario. `cleanup-wayland --dry-run` solo informa de registros marcados por UOK sin perfil asociado. Esta rama no certifica compatibilidad Wayland.


La utilidad instalada es `uok` (también puedes ejecutar `python3 ./uok` desde el repositorio). Usa `uok --help` o `uok <comando> -h` para consultar la sintaxis exacta de tu versión.

## Comandos disponibles

| Comando | Efecto |
| --- | --- |
| `uok list` | Lista las fuentes de sistema detectadas y los perfiles propios; marca el perfil registrado como actual. |
| `uok import --name N --xkb R [--keyd K]` | Copia un archivo XKB a `~/.xkb/symbols/`, valida su compilación, guarda el perfil y opcionalmente copia una configuración keyd. |
| `uok activate ID` | Activa el perfil indicado o una fuente de sistema XKB detectada. Admite ID/nombre; para fuentes del sistema también puede admitir índice o etiqueta. |
| `uok delete ID` | Elimina un perfil local cuando no requiere limpiar recursos globales ni referencias GNOME. Si existen, bloquea el borrado y conserva el perfil. |
| `uok current` | Muestra el JSON del perfil o fuente registrados como activos por UOK. |
| `uok show-keyd` | Muestra el contenido del `keyd.conf` asociado al perfil registrado, si existe. |
| `uok restore` | Vuelve a aplicar el perfil UOK guardado; sin perfil propio, intenta desactivar los remapeos keyd. **No reconstruye automáticamente los ajustes previos del escritorio.** |
| `uok editor` | Abre el editor visual GTK en una sesión gráfica. |
| `uok cleanup-wayland --dry-run` | Diagnostica registros XKB marcados por UOK sin perfil asociado. La ejecución destructiva está bloqueada en esta rama. |
| `uok doctor [--system-only] [--no-fail]` | Diagnostica el registro XKB, compilación, sesión, GNOME, IBus y keyd. |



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

Al importar un perfil personalizado en GNOME Wayland, UOK conserva los datos locales. La activación personalizada está pendiente del backend de usuario. No instala ni modifica el registro XKB del sistema.

```bash
uok list
uok activate mi_teclado
uok cleanup-wayland --dry-run
```

Cerrar sesión no habilita la activación de perfiles personalizados en esta rama.

## Diagnóstico de registros sin perfil

```bash
uok cleanup-wayland --dry-run
```

Revisa las rutas e IDs propuestos. La ejecución destructiva no está disponible.

## Diagnóstico

```bash
uok doctor
uok doctor --system-only
```

- `--system-only`: examina el registro y la compilación XKB sin el diagnóstico de sesión.
- `--no-fail`: imprime los problemas detectados sin devolver un código de error.


El diagnóstico no realiza reparaciones automáticas. Consulta [operaciones](OPERATIONS.md).
