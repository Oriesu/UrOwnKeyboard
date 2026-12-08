# Referencia de comandos (CLI)

> **Backend XKB de usuario experimental:** `uok publish ID` valida y publica un perfil bajo `$XDG_CONFIG_HOME/xkb` (por defecto `~/.config/xkb`). La selección se realiza manualmente en los ajustes nativos de GNOME si aparece. `uok unpublish ID` exige retirar antes la fuente de GNOME. No hay activación automática ni escrituras XKB globales. Se rechazan registros XML preexistentes que no sean exclusivamente de UOK. [Protocolo de pruebas](USER_XKB.md).

> **Rama de desarrollo no invasiva:** UOK no escribe en el árbol XKB de sistema. En GNOME Wayland, los perfiles nuevos se guardan localmente; su publicación de usuario es experimental y la activación automática está pendiente de validación. `cleanup-wayland --dry-run` solo informa de registros marcados por UOK sin perfil asociado. Esta rama no certifica compatibilidad Wayland.


La utilidad instalada es `uok` (también puedes ejecutar `python3 ./uok` desde el repositorio). Usa `uok --help` o `uok <comando> -h` para consultar la sintaxis exacta de tu versión.

## Comandos disponibles

| Comando | Efecto |
| --- | --- |
| `uok list` | Lista las fuentes de sistema detectadas y los perfiles propios; marca el perfil registrado como actual. |
| `uok import --name N --xkb R [--keyd K]` | Copia un archivo XKB a `~/.xkb/symbols/`, valida su compilación, guarda el perfil y opcionalmente copia una configuración keyd. |
| `uok activate ID` | Activa el perfil indicado o una fuente de sistema XKB detectada. Admite ID/nombre; para fuentes del sistema también puede admitir índice o etiqueta. |
| `uok create-shortcut-probe ID` | Crea una copia experimental con cuatro atajos Control; no activa ni publica. |
| `uok publish ID` | Valida y publica el perfil en el catálogo XKB de usuario. Experimental. |
| `uok unpublish ID` | Retira una publicación propia tras quitar la fuente de GNOME. |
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

Al importar un perfil personalizado en GNOME Wayland, UOK conserva los datos locales y valida mediante xkbcli, sin necesitar una pantalla X11. La publicación es explícita.

```bash
uok list
uok publish mi_teclado
xkbcli list
```

Selecciona la fuente desde los ajustes nativos si aparece. Si no aparece, prueba a cerrar sesión y volver a entrar. No se garantiza aún la selección ni la persistencia. Para retirarla, quítala de los ajustes y ejecuta `uok unpublish mi_teclado` antes de `uok delete mi_teclado`.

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
