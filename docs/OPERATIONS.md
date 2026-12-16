# Instalación, mantenimiento y recuperación

> **Backend XKB de usuario experimental:** `uok publish ID` valida y publica un perfil bajo `$XDG_CONFIG_HOME/xkb` (por defecto `~/.config/xkb`). La selección se realiza manualmente en los ajustes nativos de GNOME si aparece. `uok unpublish ID` exige retirar antes la fuente de GNOME. No hay activación automática ni escrituras XKB globales. Se rechazan registros XML preexistentes que no sean exclusivamente de UOK. [Protocolo de pruebas](USER_XKB.md).

> **Rama de desarrollo no invasiva:** UOK no escribe en el árbol XKB de sistema. En GNOME Wayland, los perfiles nuevos se guardan localmente; su publicación de usuario es experimental y la activación automática está pendiente de validación. `cleanup-wayland --dry-run` solo informa de registros marcados por UOK sin perfil asociado. Esta rama no certifica compatibilidad Wayland.


## Antes de instalar

`install.sh` está pensado para Debian/Ubuntu y derivadas con `apt` y `systemd`, y **modifica el sistema**. Entre otras operaciones:

- Instala dependencias GTK, Ayatana/AppIndicator, XKB y herramientas de escritorio mediante `apt`.
- Copia ejecutables Python a `~/.local/bin/`, crea autoinicio y, si detecta GNOME Shell, instala un puente opcional que no habilita automáticamente.
- No oculta indicadores nativos ni cambia las preferencias de visibilidad de los paneles o IBus.

**Revisa el código del instalador y haz una copia de seguridad de la configuración de teclado**. No uses el proyecto en una sesión crítica sin tener otro método para recuperar la entrada.

## Instalación y comprobaciones

```bash
git clone https://github.com/Oriesu/UrOwnKeyboard.git
cd UrOwnKeyboard
./install.sh
```

El instalador ya ejecuta comprobaciones de compilación Python y `uok doctor --system-only`. Después de instalar:

```bash
uok --help
uok list
uok doctor
```

En GNOME, el puente de activación utiliza el UUID `input-source-bridge@urownkeyboard`. No es necesario habilitarlo para usar los menús nativos. Si quieres probar la activación desde UOK en una versión candidata, cierra sesión y vuelve a entrar tras actualizar y habilítalo explícitamente desde el gestor de extensiones. UOK no fuerza la habilitación global de extensiones.

```bash
gnome-extensions list --enabled
# Solo si deseas probar el puente opcional:
# gnome-extensions enable input-source-bridge@urownkeyboard
```

## Dónde se guardan los datos

| Ruta | Uso |
| --- | --- |
| `~/.config/teclado-indicador/profiles/*.json` | Metadatos de perfiles UOK |
| `~/.xkb/symbols/<id>` | Símbolos XKB importados |
| `~/.config/teclado-indicador/current-profile.json` | Última configuración registrada |
| `~/.config/autostart/teclado-indicador.desktop` | Autoinicio del indicador |
| `~/.cache/urownkeyboard/indicator.log` | Salida y errores del iniciador |
| `/usr/share/X11/xkb/symbols/<id>` y reglas `evdev*` | Archivos de sistema registrados para GNOME Wayland |

Si vas a probar cambios, respalda tus perfiles, `~/.xkb/`, las preferencias del panel y, en GNOME Wayland, el registro XKB de sistema **antes** de modificarlo.

## Qué hacer si algo no funciona

### El indicador no aparece

```bash
ls -l ~/.config/autostart/teclado-indicador.desktop
cat ~/.cache/urownkeyboard/indicator.log
uok doctor
```

El instalador crea `~/.local/bin/uok-indicator-start`. Inícialo manualmente desde tu sesión gráfica para obtener diagnósticos si el autoinicio falla.

### No funciona la distribución creada en GNOME Wayland

1. Inspecciona las fuentes: `gsettings get org.gnome.desktop.input-sources sources`.
2. Comprueba si el perfil figura en `uok list` y ejecuta `uok doctor`.
3. Si acabas de importar una disposición XKB nueva, **cierra sesión y vuelve a entrar**.
4. Si hay registros técnicos sin perfil, usa `uok cleanup-wayland --dry-run` exclusivamente para diagnosticar.

Evita borrar a mano entradas arbitrarias de `/usr/share/X11/xkb`; puedes inutilizar el registro usado por otras distribuciones.

### Instalaciones anteriores a la retirada del backend invasivo

UOK ya no instala, ejecuta ni configura keyd. Los perfiles originales y sus
archivos heredados se conservan; no se migran automáticamente reglas físicas.
La actualización sin sudo no elimina componentes globales instalados por versiones
anteriores. Si keyd se instaló exclusivamente para UOK, revisa primero las
configuraciones de /etc/keyd y desactiva/desinstala el servicio manualmente.
No elimines configuraciones ajenas. El helper y la regla sudoers de UOK antiguos
pueden retirarse explícitamente tras comprobar que pertenecen a UOK.


### El registro XKB está dañado

```bash
uok doctor --system-only
```

`uok doctor` solo diagnostica. No modifica ni reinstala paquetes del sistema.


## Desinstalación

Desde la carpeta del repositorio:

```bash
./uninstall.sh
```

El desinstalador retira los binarios instalados, autoinicio y extensión GNOME local. **No borra las configuraciones importadas** de `~/.config/teclado-indicador/`. **No garantiza revertir** modificaciones de indicadores del escritorio, la configuración global de keyd ni los layouts XKB de sistema previamente registrados para GNOME Wayland.

Antes de desinstalar, revisa `uok cleanup-wayland --dry-run`. El diagnóstico no retira archivos del sistema.

## Resumen de comprobaciones sin efectos destructivos

```bash
uok list
uok current
uok report
uok doctor --system-only
uok cleanup-wayland --dry-run
```

Consulta también la [referencia CLI](CLI.md) y las [limitaciones de compatibilidad](COMPATIBILITY.md).

### Editor: geometría y capas

El selector de geometría del editor permite usar las capacidades anunciadas por
Linux automáticamente, representar la distribución XKB, o elegir una plantilla
ANSI, ISO o JIS. Son plantillas orientativas: sysfs no determina la forma
física ni el porcentaje de tamaño del teclado. El bloque numérico se puede activar
manualmente y una tecla capturada permanece disponible aunque se cambie de
plantilla. No se eliminan ediciones ni reglas al cambiar de vista.

El panel de atajos comparte las filas y el bloque numérico del editor. AltGr y
Shift+AltGr permiten consultar los niveles nominales del símbolo original, sin
afirmar que todos los tipos XKB o estados de NumLock correspondan a esos niveles.
Restablecer capa elimina las asignaciones manuales cuyo primer paso tiene
exactamente los modificadores seleccionados, conserva las demás y no modifica la
referencia. La operación solo se persiste al guardar.

F1–F24 y las posiciones del teclado numérico se pueden capturar y asignar en la
simulación local; no se anuncian como remapeos globales si el compilador los
rechaza. KP7 es una posición física distinta de la tecla 7 de la fila superior;
KP_7 es un keysym lógico, no una posición.

### Comprobación del catálogo de referencias

```bash
python3 -m uok_backends.references
python3 -m unittest discover -s tests -p test_references.py -v
/usr/bin/python3 -m unittest discover -s tests -p test_gtk_geometry.py -v
```

La primera orden comprueba los niveles Normal y Shift de las referencias XKB
instaladas sin cambiar la configuración. En el entorno Debian 13 de desarrollo se
pudieron leer 592 de 593 referencias externas; `custom` necesita sus propios
símbolos. Esto no certifica la publicación. Las pruebas de grupos mixtos y
modificadores se ampliaron a variantes de distintos alfabetos. En combinaciones
con el perfil base Dvorak, Colemak y Neo han mostrado discrepancias de Caps Lock
en grupos de atajos compartidos; la verificación debe seguir rechazando los
mapas que no reproducen los símbolos y modificadores previstos. No es un rechazo
general de todas las configuraciones de esas dos referencias.

Para renovar el indicador tras actualizar: `uok restart-indicator`. Si el menú sigue antiguo, cierra sesión y vuelve a entrar; `uok report` ejecuta el informe directamente sin depender del proceso del indicador.

## Comprobaciones automatizadas

`python3 scripts/check-tests.py` ejecuta la suite y enumera todas las pruebas
omitidas. `--require-all` convierte cualquier omisión en fallo, para impedir
que una ejecución sin GTK o sin xkbcli moderno parezca una integración completa.

El flujo de GitHub Actions prepara Debian estable (Trixie) y Debian Sid con
XKB, GTK 3 y una pantalla virtual Xvfb; ejecuta las pruebas como usuario sin
privilegios. Sid exige cero omisiones para detectar una dependencia ausente
o una regresión. Trixie permite las omisiones explícitas de pruebas que
requieren xkbcli moderno. Se trata de pruebas de compilación y widgets, no de
una certificación de GNOME Shell, Wayland ni hardware físico.
