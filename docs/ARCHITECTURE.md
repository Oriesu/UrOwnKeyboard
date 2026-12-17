# Arquitectura y mantenimiento

> **Backend XKB de usuario:** importar o crear un perfil lo publica automáticamente bajo `$XDG_CONFIG_HOME/xkb`. En GNOME Wayland, el indicador y el CLI registran la fuente propia y solicitan su activación explícita mediante el puente. `uok publish` queda para recuperación o republicación. No hay escrituras XKB globales ni modificaciones de registros ajenos. [Protocolo de pruebas](USER_XKB.md).
>
> **Rama de desarrollo:** la compatibilidad de cada escritorio sigue pendiente de validación funcional. `cleanup-wayland --dry-run` sigue siendo exclusivamente diagnóstico.


## Componentes principales

| Ruta | Responsabilidad |
| --- | --- |
| `uok` | CLI, importación, activación, limpieza de registros Wayland, diagnósticos |
| `teclado-indicador.py` | Indicador GTK/AppIndicator, menú, selección y actualización de perfiles |
| `uok-layout-editor.py` | Edición visual XKB y atajos UOK; exportación/importación |
| `uok_xkb_symbols.py`, `uok_xkb_sources.py` | Utilidades XKB y lectura de fuentes |
| `uok_backends/profile_store.py` | Identificadores, creación con publicación, persistencia y duplicados de perfiles |
| `uok_backends/system_sources.py` | Fuentes de escritorio GNOME, KDE, XFCE, LXQt e IBus |
| `uok_backends/system_xkb_install.py` | Verificación de registros XKB existentes y fuentes GNOME Wayland |
| `uok_backends/gnome_wayland.py`, `overrides.py` | Selección GNOME Wayland e integración con el indicador |
| `uok_backends/{kde,xfce,mate,cinnamon,lxqt}.py` | Adaptadores X11 y apertura de ajustes nativos |
| `gnome-extension/` | Puente opcional para procesar solicitudes de fuente, sin modificar indicadores |
| `install.sh`, `uninstall.sh`, `make-release.sh` | Instalación, desinstalación y empaquetado |

## Flujo de datos

1. **Importar:** el editor y el indicador utilizan `uok import`, que crea el archivo XKB y JSON, publica el mapa XKB de usuario y revierte los archivos nuevos ante fallos ordinarios. No activa el perfil.
2. **Activar en X11:** se ejecuta XKB sin remapeos externos.
3. **Registrar y activar en GNOME Wayland:** el puente v6 refresca el catálogo de ambos gestores de Shell 50. La creación verifica la visibilidad de la nueva fuente sin seleccionarla; la activación verifica el registro antes de solicitar su selección exacta.
4. **Estado visible:** `current-profile.json` almacena la selección registrada y el indicador filtra fuentes técnicas duplicadas de UOK.
5. **Eliminar:** UOK conserva el perfil cuando detecta recursos globales o referencias GNOME que impedirían un borrado seguro.

La extensión GNOME Shell recibe solicitudes de cambio de fuente por D-Bus y confirma el estado activo. Esto no equivale a compatibilidad universal con otros compositores Wayland.

## Privilegios y alcance

El backend de registro XKB global para GNOME Wayland está bloqueado en esta rama. No se usa un helper privilegiado para remapeos.

Los adaptadores ya no modifican archivos del panel ni preferencias de visibilidad de IBus.

## Comprobaciones de desarrollo

Verificaciones estáticas, ejecutadas desde la raíz del repositorio:

```bash
python3 -m py_compile uok teclado-indicador.py uok-layout-editor.py uok_xkb_symbols.py uok_xkb_sources.py
find uok_backends -type f -name '*.py' -exec python3 -m py_compile {} \;
bash -n install.sh uninstall.sh make-release.sh
python3 uok --help
```

Comprobaciones no destructivas en un entorno Linux apropiado:

```bash
python3 uok list
python3 uok doctor --system-only
python3 uok cleanup-wayland --dry-run
```

Las pruebas de **importación, activación, eliminación y recuperación** sí cambian archivos o el estado del teclado. Hazlas en una sesión o máquina de pruebas con un segundo método de entrada y copias de seguridad. No se incluye aquí una afirmación de que exista una matriz de CI automatizada o de que todos los escritorios hayan sido validados.

## Empaquetado

```bash
./make-release.sh dev
```

Genera un archivo `release/UrOwnKeyboard-dev.tar.gz` con los scripts, los backends y la documentación del proyecto. El script comprueba compilación Python y sintaxis de algunos scripts de shell antes de empaquetar.

## Trabajos técnicos pendientes

- Añadir pruebas automatizadas y una matriz de escritorios/servidores gráficos en CI.
- Verificar las versiones declaradas de GNOME Shell y documentar resultados reales por distribución.
- Validar la convivencia con indicadores nativos.
- Validar en distintas sesiones GNOME Wayland la activación inmediatamente después de registrar una fuente.

## Métodos de entrada nativos

El catálogo IBus y las fuentes nativas se representan por tipo e identificador, no por un archivo de símbolos XKB. El módulo `ime.py` consulta motores instalados sin arrancar servicios. En GNOME Wayland, el puente v7 comprueba la presencia exacta de cada fuente, confirma la activación y permite revertir cambios de registro si el estado sigue siendo verificable. La composición permanece en IBus; Fcitx5 y un modelo propio de reglas de composición son extensiones pendientes.
