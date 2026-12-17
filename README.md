# UrOwnKeyboard (UOK)

> **Backend XKB de usuario:** importar o crear una configuración publica automáticamente el perfil bajo `$XDG_CONFIG_HOME/xkb` (por defecto `~/.config/xkb`), sin activar ni modificar la fuente actual. En GNOME Shell 50, la creación refresca y registra la fuente propia en el selector nativo sin seleccionarla; elegirla desde UOK la activa mediante el puente. `uok publish ID` queda como comando de recuperación o republicación de perfiles existentes. No hay escrituras XKB globales; se rechazan registros XML ajenos. [Protocolo de pruebas](docs/USER_XKB.md).

> **Rama de desarrollo no invasiva:** no se escribe en el árbol XKB de sistema. La publicación local es automática y la activación en GNOME Wayland requiere un puente operativo. El soporte de los demás escritorios sigue pendiente de validación. `cleanup-wayland --dry-run` solo informa de registros marcados por UOK sin perfil asociado.


**UrOwnKeyboard** es un gestor de distribuciones de teclado personalizadas para Linux. Utiliza configuraciones **XKB** y atajos nativos donde existe un backend compatible y ofrece una CLI, un indicador de escritorio y un editor visual GTK.

El proyecto está en desarrollo. Implementa varias integraciones de escritorio, pero **la presencia de código para un entorno no equivale a compatibilidad verificada en todas sus versiones**.

## Principio de diseño

El usuario gestiona teclados, perfiles y atajos; UOK se encarga de los detalles técnicos del entorno. Las operaciones habituales deben ser completas, seguras y coherentes entre CLI, indicador y editor, sin exigir modificaciones manuales de archivos del sistema. [Criterios de diseño y aceptación](docs/DESIGN_PRINCIPLES.md).

## Qué permite hacer

- Crear, importar, activar y eliminar perfiles de teclado XKB.
- Editar visualmente las cuatro capas de símbolos (normal, Shift, AltGr y Shift+AltGr) y exportar el resultado.
- Personalizar atajos mediante el backend nativo de UOK.
- Mostrar tanto las fuentes de entrada detectadas del sistema como los perfiles propios, sin duplicar en el menú los perfiles registrados internamente para GNOME Wayland.
- Gestionar perfiles desde el indicador o desde `uok`; ejecutar diagnósticos y buscar registros UOK obsoletos en GNOME Wayland.
- Convivir con los indicadores nativos del escritorio, sin ocultarlos ni cambiar las preferencias del panel.

## Compatibilidad y limitaciones

| Entorno | Implementación existente | Observaciones |
| --- | --- | --- |
| GNOME en X11 | Fuentes GNOME/XKB, CLI, editor e indicador | Requiere revisar la integración AppIndicator y la extensión en cada versión |
| GNOME en Wayland | Integración **experimental** para perfiles XKB personalizados | Activación personalizada pendiente del backend de usuario |
| KDE Plasma, XFCE, MATE, Cinnamon y LXQt en X11 | Detección de fuentes y adaptadores de ajustes | Compatibilidad práctica dependiente de versión, distribución y configuración del panel |
| Otros escritorios Wayland | Sin soporte general garantizado | No se debe asumir que `setxkbmap` cambia el mapa nativo Wayland |

En GNOME Wayland, la activación de fuentes IBus no XKB **no está cubierta** por la ruta especial del indicador.

Más información: [compatibilidad](docs/COMPATIBILITY.md).

## Instalación

**Objetivo del instalador:** Ubuntu, Debian y derivadas con `apt`, sesión gráfica y `systemd`. Antes de ejecutarlo, [lee los cambios de sistema que realiza](docs/OPERATIONS.md): instala paquetes del sistema, habilita autoinicio e instala un puente GNOME opcional sin habilitarlo automáticamente. No modifica preferencias del panel para ocultar indicadores. No es una instalación aislada dentro del directorio del repositorio.

```bash
git clone https://github.com/Oriesu/UrOwnKeyboard.git
cd UrOwnKeyboard
./install.sh
```

El script comprueba sintaxis Python y el registro XKB antes de copiar los componentes. Puede solicitar privilegios administrativos. El puente GNOME no se habilita automáticamente.

No ejecutes el instalador ni importes disposiciones de terceros sin revisar primero los archivos XKB que van a aplicarse.

## Inicio rápido

```bash
uok list
uok import --name "Mi teclado" --xkb ./mi_teclado
uok import --name "Teclado con atajos" --xkb ./mi_teclado
uok activate mi_teclado
uok current
uok report
uok editor
uok doctor
```

El ID real del perfil aparece en `uok list`. También puedes activar una fuente XKB detectada del sistema, por ejemplo `uok activate es` si está disponible.

Para consultar perfiles técnicos de GNOME Wayland que hayan quedado obsoletos, comienza **siempre** por:

```bash
uok cleanup-wayland --dry-run
```

La limpieza real modifica fuentes GNOME y, cuando corresponde, archivos XKB de sistema.

**Referencia completa:** [comandos y ejemplos](docs/CLI.md).

## Indicador y editor visual

El indicador muestra fuentes de sistema y perfiles UOK. Desde él puedes activar una configuración, consultar su estado, abrir el editor, importar perfiles, acceder a los ajustes del escritorio, eliminar un perfil o recargar la lista.

El editor se abre con `uok editor` o desde **New configuration → Open visual editor**. Permite partir de una fuente existente, modificar símbolos por tecla y niveles, capturar teclas adicionales, personalizar atajos, exportar XKB y guardar el resultado como perfil UOK. La barra superior separa **Editar configuración** (actualiza el mismo perfil) y **Nueva configuración** (crea y publica otro perfil con su distribución y sus atajos).

En **GNOME Wayland**, «Añadir configuración» publica el perfil en el catálogo XKB del usuario. En GNOME Shell 50, el puente refresca el catálogo y registra la nueva fuente sin seleccionarla. Elegirla en el indicador la activa. Si GNOME no confirma el registro, el perfil publicado se conserva y se informa del problema.

## Métodos de entrada (IME)

Para chino, japonés, coreano y otros sistemas de composición, UOK puede
consultar los motores IBus instalados y, en GNOME Wayland con el puente v7,
añadirlos, seleccionarlos y retirarlos del selector nativo. Abre
«Métodos de entrada…» en el editor o indicador, o usa `uok ime catalog`.
El catálogo combina motores anunciados por IBus y paquetes de los repositorios
APT configurados. Instalar y desinstalar requieren una decisión explícita y
autorización del sistema; desactivar restaura la distribución XKB anterior.
El propio motor gestiona la composición y sus candidatos; UOK no captura
pulsaciones ni instala motores automáticamente. Los perfiles XKB y los IME
son fuentes distintas. Los métodos personalizados permiten crear diccionarios Unicode,
con candidatos y prioridades, importarlos y exportarlos en JSON, y publicarlos
en el directorio de usuario mediante m17n (experimental). Desde el catálogo,
abre «Métodos personalizados…», guarda el diccionario y selecciona su fila
para publicarlo y activarlo. Requiere ibus-m17n; si IBus no recarga el catálogo,
vuelve a entrar en la sesión. La escritura efectiva y Fcitx5 siguen pendientes
de validación o implementación.

## Documentación

- [CLI: comandos, opciones y ejemplos](docs/CLI.md)
- [Compatibilidad: escritorios y GNOME Wayland](docs/COMPATIBILITY.md)
- [Instalación, seguridad, diagnóstico y desinstalación](docs/OPERATIONS.md)
- [Arquitectura, archivos y verificaciones](docs/ARCHITECTURE.md)

## Estado del proyecto

Se trata de una herramienta en evolución, no de un producto validado de forma exhaustiva en todas las combinaciones de sesión y escritorio. La ruta GNOME Wayland, la detección de perfiles del sistema, la convivencia con indicadores nativos y la limpieza de fuentes requieren pruebas en entornos reales.

El repositorio no incluye actualmente un archivo `LICENSE`; su disponibilidad pública en GitHub **no establece por sí misma una licencia de reutilización**.

### Atajos configurables en el perfil

La rama de desarrollo incorpora una primera integración experimental de
los atajos manuales con los perfiles normales en GNOME Wayland (Shell 50).
No se crea una distribución adicional ni se modifica el XKB original.
Usa `uok shortcuts --help` y consulta la
[referencia de comandos](docs/CLI.md#atajos-por-perfil-gnome-wayland-experimental)
para configurar referencias, remapeos, importación y exportación.
El panel bajo el teclado de la distribución seleccionada comparte configuración con `uok shortcuts edit ID`. Las secuencias y macros se pueden diseñar y simular localmente, sin ejecución global.

El visor propio permite mostrar distribuciones locales/publicadas sin depender del registro de gkbd. Las vistas del teclado tienen zoom independiente (Ctrl++, Ctrl+−, Ctrl+0, Ctrl+rueda). Tras actualizar, ejecuta `uok restart-indicator` para renovar el indicador en la sesión actual.
