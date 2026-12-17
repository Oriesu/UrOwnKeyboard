# Compatibilidad y sesiones gráficas

> **Backend XKB de usuario:** importar o crear un perfil lo publica automáticamente bajo `$XDG_CONFIG_HOME/xkb`. En GNOME Wayland, el indicador y el CLI registran la fuente propia y solicitan su activación explícita mediante el puente. `uok publish` queda para recuperación o republicación. No hay escrituras XKB globales ni modificaciones de registros ajenos. [Protocolo de pruebas](USER_XKB.md).
>
> **Rama de desarrollo:** la compatibilidad de cada escritorio sigue pendiente de validación funcional. `cleanup-wayland --dry-run` sigue siendo exclusivamente diagnóstico.


## Alcance

UrOwnKeyboard utiliza **XKB** para definir caracteres y el backend nativo para atajos compatibles. No todos los servidores gráficos ni los escritorios gestionan el cambio de fuente de entrada del mismo modo.

La matriz describe **rutas implementadas en el código**, no una batería de pruebas completada en todas las distribuciones/versiones:

| Sesión | Ruta de integración | Precaución |
| --- | --- | --- |
| GNOME X11 | `gsettings`, XKB, indicador, extensión local | El indicador depende del entorno de panel/extensiones; comprobar cada versión de GNOME |
| GNOME Wayland | Fuente `gsettings` + publicación XKB de usuario + extensión GNOME Shell | **En transición**; nuevos registros globales bloqueados |
| KDE Plasma X11 | Fuentes de `kxkbrc` y XKB; apertura de ajustes | No modifica las preferencias del panel |
| XFCE X11 | `xfconf`, XKB y ajustes de teclado | No retira componentes del panel |
| MATE X11 | Fuentes XKB/GNOME/IBus y ajustes de teclado | Conserva indicadores nativos |
| Cinnamon X11 | Ajustes Cinnamon y fuentes XKB/GNOME | Integración del panel dependiente del entorno |
| LXQt X11 | Configuración LXQt y XKB | No reescribe `panel.conf` ni retira bandejas |
| Otros Wayland | Ninguna ruta nativa equivalente a GNOME garantizada | No asumas compatibilidad porque exista `DISPLAY`/Xwayland |

El puente GNOME opcional declara versiones candidatas **45–49** (formato de módulos ES de GNOME 45+); la declaración no certifica compatibilidad. GNOME 50 y posteriores requieren validación separada.

## Por qué GNOME Wayland necesita tratamiento especial

En X11, UOK puede aplicar una distribución XKB usando `setxkbmap` y `xkbcomp`. En GNOME Wayland el compositor administra las fuentes de entrada; aplicar XKB sobre Xwayland no basta para el teclado de aplicaciones Wayland nativas.

Ruta implementada para un perfil UOK:

1. Importación: copia y valida el archivo XKB; guarda un perfil JSON de UOK.
2. Publicación automática: instala y verifica el mapa en el catálogo XKB del usuario. No cambia la fuente activa ni escribe en el árbol XKB de sistema.
3. GNOME Shell 50: al crear el perfil se refresca el catálogo XKB y añade si falta una fuente `('xkb', '<id>')` a `org.gnome.desktop.input-sources`.
4. Activación: solicita a GNOME Shell/GSettings el cambio de fuente mediante el puente nativo cuando está disponible.
5. Presentación: el indicador muestra un único perfil UOK y oculta su fuente técnica duplicada de la lista.

Las antiguas operaciones privilegiadas de registro están bloqueadas. La publicación de usuario y la selección mediante GNOME están implementadas; queda ampliar la validación funcional a otras sesiones y versiones.

## Fuentes del sistema y perfiles propios

- **Fuente de sistema:** distribución que ya figura en la configuración del escritorio; no pertenece a UOK y no debe borrarse mediante `uok delete`.
- **Perfil UOK:** entrada JSON bajo `~/.config/teclado-indicador/profiles/` con referencia a un archivo XKB y atajos UOK opcionales.
- **Registro técnico en GNOME Wayland:** representación de sistema creada por UOK para que GNOME reconozca el perfil; normalmente no se muestra como segundo elemento en el menú.

`uok list` permite distinguir entre **System sources** y **UOK profiles**. El marcador `+ wayland` indica metadatos de registro; no certifica que todas las aplicaciones hayan recargado el mapa.

## Indicadores nativos

UOK no oculta indicadores nativos de GNOME, IBus, Plasma, XFCE, MATE, Cinnamon ni LXQt. Su indicador puede coexistir con ellos. La deduplicación dentro de la propia interfaz UOK sigue siendo independiente de los menús nativos.

## Límites conocidos

- No hay soporte Wayland genérico para KDE, Sway, Hyprland u otros compositores mediante la ruta GNOME.
- Las fuentes IBus **no XKB** no se pueden activar desde la CLI, y el adaptador GNOME Wayland del indicador las bloquea.
- La activación en Xwayland es un intento de sincronización, no una prueba de que un cliente haya adoptado la disposición.
- La limpieza de registros antiguos es exclusivamente diagnóstica con `--dry-run`.
