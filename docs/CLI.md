# Referencia de comandos (CLI)

> **Backend XKB de usuario:** la importación y la creación visual guardan y publican automáticamente bajo `$XDG_CONFIG_HOME/xkb` (por defecto `~/.config/xkb`). La publicación valida el mapa antes y después de instalarlo; no cambia el teclado activo. En GNOME Shell 50, la creación refresca y registra su fuente propia sin seleccionarla; `uok activate ID` vuelve a comprobar el registro antes de activar. `uok publish ID` se conserva para recuperar perfiles antiguos o republicar explícitamente. No hay escrituras XKB globales y se rechazan registros XML ajenos a UOK. [Protocolo de pruebas](USER_XKB.md).
>
> **Rama de desarrollo no invasiva:** la activación nativa fuera de GNOME Wayland sigue pendiente de validación. `cleanup-wayland --dry-run` solo informa de registros marcados por UOK sin perfil asociado.

La utilidad instalada es `uok` (también puedes ejecutar `python3 ./uok` desde el repositorio). Usa `uok --help` o `uok <comando> -h` para consultar la sintaxis exacta de tu versión.

## Comandos disponibles

| Comando | Efecto |
| --- | --- |
| `uok list` | Lista las fuentes de sistema detectadas y los perfiles propios; marca el perfil registrado como actual. |
| `uok import --name N --xkb R [--shortcuts JSON]` | Copia un archivo XKB a `~/.xkb/symbols/`, valida su compilación, guarda y publica el perfil, opcionalmente importa atajos UOK. |
| `uok activate ID` | Activa el perfil indicado o una fuente de sistema detectada (XKB o IBus en GNOME Wayland). Admite ID/nombre; para fuentes del sistema también puede admitir índice o etiqueta. |
| `uok create-shortcut-probe ID` | Crea una copia experimental con cuatro atajos Control; no activa ni publica. |
| `uok publish ID` | Republica o recupera un perfil local existente; no es necesario al crearlo. |
| `uok unpublish ID` | Retira una publicación propia conservando el perfil local. |
| `uok delete ID` | Elimina un perfil local cuando no requiere limpiar recursos globales ni referencias GNOME. Si existen, bloquea el borrado y conserva el perfil. |
| `uok current` | Muestra el JSON del perfil o fuente registrados como activos por UOK. |
| `uok report` | Muestra el informe completo de perfiles, publicación y atajos. |
| `uok restart-indicator` | Reinicia únicamente el indicador UOK de esta sesión. |
| `uok restore` | Vuelve a aplicar el perfil UOK guardado; sin perfil propio, deja la fuente sin cambios. **No reconstruye automáticamente los ajustes previos del escritorio.** |
| `uok editor` | Abre el editor visual GTK en una sesión gráfica. |
| `uok cleanup-wayland --dry-run` | Diagnostica registros XKB marcados por UOK sin perfil asociado. La ejecución destructiva está bloqueada en esta rama. |
| `uok repair-publication uok_ID` | Restaura una publicación local dañada desde el original que coincide exactamente con el registro. |
| `uok unpublish-orphan ID` | Retira exclusivamente una publicación local intacta y sin perfil ni fuente GNOME, por ID exacto. |
| `uok doctor [--system-only / --hardware / --profiles] [--no-fail]` | Diagnostica el registro XKB, compilación, sesión, GNOME e IBus. |



## Diagnóstico de perfiles y publicaciones

```bash
uok doctor --profiles
```

Distingue perfiles locales, publicaciones intactas, configuradas, registros
duplicados o ilegibles, originales ausentes, publicaciones dañadas y huérfanas.
Los archivos sin registro verificable se conservan; el prefijo `uok_` no demuestra
propiedad. El diagnóstico no modifica XKB ni las fuentes nativas; devuelve 2
si detecta anomalías o no puede verificar el estado (salvo `--no-fail`).

En GNOME Wayland, para retirar una publicación huérfana intacta previamente
diagnosticada, selecciona escritura normal y retira su fuente de GNOME si
todavía figura allí. Luego usa su ID de publicación completo:

```bash
uok unpublish-orphan uok_ID
```

No elimina perfiles ni toca registros globales. Se bloquea si existe algún
registro de perfil ilegible, si el ID tiene perfil, si GNOME no confirma
que la fuente está ausente o si los archivos no coinciden con el registro.
Los sondeos experimentales quedan fuera de esta operación. Para reparar una
publicación dañada, conservando el perfil, selecciona escritura normal y retira
su fuente de GNOME. Ejecuta:

```bash
uok repair-publication uok_ID
uok doctor --profiles
```

Solo se recuperan símbolos y tipos cuyos hashes se puedan reconstruir exactamente
a partir del perfil y del registro UOK intacto. Si las reglas compartidas faltan,
se recuperan cuando todas las demás publicaciones compartidas son verificables.
Se guardan los archivos dañados en un directorio privado de respaldo indicado
por el comando. No se toca la fuente activa; tras la reparación puede activarse
de nuevo el perfil. Los registros dañados o ajenos, las reglas modificadas y
los originales que no coinciden se conservan para recuperación manual. Si el perfil
sigue existiendo y su publicación es válida o está ausente, usa `uok publish ID`
para republicar. `cleanup-wayland --dry-run` continúa exclusivamente como
diagnóstico de registros globales heredados.

## Métodos de entrada (IME)

Los métodos de composición permiten introducir caracteres que no caben
en una distribución física, mediante un motor existente como Pinyin,
Rime, Mozc o Hangul. UOK no crea un XKB para esos motores ni cambia sus
diccionarios; los selecciona a través de GNOME. Requiere un IBus activo
y el motor instalado previamente, además del puente GNOME v7 para
añadir y retirar fuentes. En otros escritorios solo se consulta el catálogo.

```bash
uok ime list
uok ime catalog
uok ime install NOMBRE_DEL_PAQUETE
uok ime refresh
uok ime activate ID_DEL_MOTOR
uok ime deactivate
uok current
uok ime editor
```

Usa el identificador exacto que devuelve la lista, pues depende del motor
instalado. Activar añade automáticamente la fuente si falta; desactivar
restaura la última distribución XKB conocida (o una XKB ya configurada).
La lista de fuentes GNOME puede conservar varias fuentes IME, aunque solo
una se selecciona a la vez. `uok ime add ID_DEL_MOTOR` permite añadir sin
activar; `uok ime remove ID_DEL_MOTOR` quita solo una fuente nativa inactiva.
`uok ime uninstall NOMBRE_DEL_PAQUETE` retira un paquete y sus fuentes
identificadas, previa comprobación de dependencias y con escritura normal
activa. No purga configuraciones ni ejecuta autoremove. Si no puede verificar
qué paquete proporciona una fuente o la retirada afectaría a otros paquetes,
se bloquea. Instalar utiliza APT y requiere pkexec; los repositorios se consultan
sin actualizar sus índices automáticamente. Un paquete puede contener varios
motores, que aparecen individualmente tras su instalación y detección por IBus.
Si IBus aún no anuncia un motor instalado, «Activar» permite confirmar una
recarga de su caché y reinicio del servicio en la sesión actual, desde
escritura normal. No requiere sudo ni altera las fuentes GNOME. Si aparecen
varios motores del paquete, elige el deseado de la lista; no se selecciona
uno arbitrariamente. El equivalente explícito por CLI es `uok ime refresh`,
seguido de `uok ime list` y la activación del identificador exacto. Si IBus
o GNOME no confirman la recarga, cierra sesión y vuelve a entrar.
También se puede seleccionar con `uok activate ibus:ID_DEL_MOTOR`. El gestor
gráfico se abre desde el editor o indicador y contiene un campo de prueba.
Los métodos instalados o publicados se distinguen con nombre en negrita
y un icono de estado; «Solo instalados» filtra el catálogo sin alterar su
contenido ni la selección activa del sistema.

En GNOME Shell 50, UOK conserva la distribución XKB de escritura normal
al activar un IME, y permite cambiarla mediante UOK sin desactivar el motor.
El puente confirma el mapa solicitado y el motor IBus; la composición efectiva
debe comprobarse en el campo de texto. «Modo de escritura…» ofrece las
propiedades de selección publicadas por el motor (por ejemplo Hiragana).
El botón «Reactivar» permite volver a solicitar el modo de composición de
Anthy: si está en Latin, se selecciona Hiragana únicamente si el motor
anuncia esa propiedad y se verifica su estado; otros modos japoneses
seleccionados se conservan. Si no se confirma el modo, se indica
explícitamente. El campo de prueba puede usar el módulo GTK3 IBus directo
(solo en ese campo; por defecto cuando se detecta ibus-gtk3 y se confirma
la activación). Para evitar un fallo nativo de GTK3/Wayland, los modos normal
y directo tienen campos distintos, con un mismo búfer de texto y módulos
fijos desde su creación. No se cambia el módulo de un campo activo.
El texto ya introducido no se transforma al activar el motor.
«Atajo…» asigna opcionalmente una combinación nativa de GNOME a cada motor,
sin asignación por defecto y sin interceptar el teclado. Se rechazan conflictos
con otros atajos nativos de GNOME (incluidos los de otros IME) y con las salidas
lógicas de remapeos explícitos de perfiles UOK. Se comprueba también al guardar
o crear un perfil con nuevos remapeos. No se pueden detectar todos los atajos
privados de cada aplicación ni los borradores sin ejecución global. El indicador permite alternar
el último método y volver a la distribución normal. En GNOME Shell 50 con
el puente v9, el texto «Métodos de entrada» abre el gestor y el interruptor
nativo situado a su derecha alterna el método sin abrirlo. Si el panel
nativo no está disponible, se conserva AppIndicator con la casilla de alternancia.

```bash
uok ime toggle anthy
uok ime toggle
```

El catálogo verifica la instalación mediante dpkg y la propiedad del motor;
un anuncio obsoleto de IBus no permite activar ni añadir una fuente. La
desinstalación recarga el registro de IBus desde escritura normal; si la recarga
no se confirma, la activación del motor desinstalado permanece bloqueada.
Las fuentes antiguas no disponibles se pueden retirar del gestor o con
`uok ime remove ID` desde escritura normal.

Al activar Anthy, UOK desasigna sus atajos nativos de alternancia entre
escritura latina y composición (incluido Ctrl+,) en los tres preajustes.
En libpinyin/libbopomofo desasigna la alternancia chino/inglés y configura inicio
en chino. En motores ibus-table, como CangJie, desasigna la alternancia
tabla/entrada directa y configura el modo tabla. Son preferencias persistentes del motor, no un interceptor; se
conservan los atajos de conversión y candidatos y no se cambian los atajos de
GNOME. Los motores sin un adaptador explícito mantienen sus propios atajos y
se informa de esta limitación.

La integración de mapa y modos requiere el puente v8 o posterior y una nueva sesión de
GNOME si el puente anterior sigue cargado. La verificación en sesión real
sigue pendiente.

### Métodos personalizados

Abre «Métodos personalizados…» en el gestor IME. Las reglas contienen
secuencia (1–32 letras ASCII minúsculas), resultado Unicode y prioridad
entera (0–1 000 000, mayor primero). Se permiten varios candidatos por
secuencia y prefijos compartidos; se rechazan duplicados equivalentes en NFC.
El formato JSON versión 1 es portable y no admite código ejecutable:

```json
{
  "version": 1,
  "id": "simbolos",
  "name": "Símbolos y expresiones",
  "rules": [
    {"code": "ni", "output": "你", "priority": 10},
    {"code": "ni", "output": "尼", "priority": 5},
    {"code": "pi", "output": "π", "priority": 10}
  ]
}
```

```bash
uok ime custom import simbolos.json
uok ime custom list
uok ime custom validate simbolos
uok ime custom preview simbolos ni
uok ime custom export simbolos copia.json
uok ime install ibus-m17n
uok ime custom publish simbolos
uok ime custom activate simbolos
uok ime deactivate
uok ime custom unpublish simbolos
uok ime custom remove simbolos
```

El catálogo principal contiene los diccionarios personalizados locales:
Publicar / Retirar publicación gestionan los archivos m17n sin sudo y
Activar / Desactivar seleccionan la fuente nativa. El motor debe anunciar
el identificador exacto antes de activarlo. La publicación genera únicamente
un archivo MIM y una entrada identificada en el registro m17n del usuario,
validando el método mediante libm17n en un directorio temporal. No arranca
un motor propio ni reinicia IBus; si falta el método en el catálogo, cierra
sesión y vuelve a entrar. Teclea la secuencia seguida de espacio para abrir
candidatos, usa flechas arriba/abajo y confirma con Enter o espacio; Escape
cancela. El flujo nativo se considera experimental hasta comprobarlo en
una sesión GNOME real. Para republicar cambios, desactiva y retira primero
la publicación; desinstalar ibus-m17n está bloqueado mientras queden
diccionarios UOK publicados. Eliminar un diccionario local exige retirar su
publicación previamente. No se modifican diccionarios ajenos ni archivos del sistema.

## Vista de configuración activa

La opción «Show full configuration» del indicador abre una única ventana
de teclado con la distribución actual, el IME, la referencia de atajos y
las excepciones personalizadas (atajos, combinaciones y macros). Las reglas
heredadas automáticamente no se enumeran. Las reglas locales y las que no
han sido confirmadas por el puente se señalan de forma explícita. Si GNOME
no confirma el mapa subyacente del IME, no se inventa una distribución.
El informe técnico de todos los perfiles sigue disponible en `uok report`.

## Crear y activar un perfil

```bash
uok import --name "Mi teclado" --xkb ./mi_teclado.xkb
uok list
uok activate mi_teclado
uok current
```

El nombre debe ser distinto de los perfiles UOK y las fuentes añadidas al sistema. La combinación de mapa XKB compilado y atajos también debe ser distinta (cambiar solo el nombre, comentarios o formato no crea un perfil nuevo). Una distribución instalada pero no añadida puede importarse sin modificar ninguna tecla. **Utiliza el ID devuelto por `uok list`**; no asumas que el nombre visible y el ID son iguales.

Para remapeos físicos opcionales:

```bash
uok import --name "Mi teclado" --xkb ./mi_teclado.xkb
uok activate mi_teclado
uok report
```

El archivo XKB debe compilar; si falla la validación, la importación se cancela.

## Fuentes normales del sistema

```bash
uok list
uok activate es
```

Solo se pueden activar fuentes **XKB** desde la CLI; las fuentes IBus no XKB pueden mostrarse pero su activación no está implementada en esta ruta.

## GNOME Wayland

La importación valida y publica mediante xkbcli, sin necesitar una pantalla X11.

```bash
uok import --name "Mi teclado" --xkb ./mi_teclado.xkb
uok list
uok activate mi_teclado
```

En la interfaz gráfica basta con «Añadir configuración» (o importar desde el indicador) y seleccionar el nuevo perfil desde el menú. GNOME Shell 50 necesita el puente v6 o posterior para refrescar ambos catálogos XKB sin reiniciar la sesión por cada perfil nuevo. Tras actualizar el puente, cierra sesión y vuelve a entrar una vez. Si la publicación falla, se cancela la creación y se conserva la configuración anterior; si el estado de una publicación incompleta no se puede descartar, se conserva el perfil local para recuperarlo. Se requiere un puente GNOME operativo para registrar y seleccionar automáticamente la fuente en GNOME Wayland. El comando `uok publish` queda disponible para perfiles antiguos y recuperación explícita, no como paso obligatorio.

## Diagnóstico de registros sin perfil

```bash
uok cleanup-wayland --dry-run
```

Revisa las rutas e IDs propuestos. La ejecución destructiva no está disponible.

## Diagnóstico

```bash
uok doctor
uok doctor --system-only
uok doctor --hardware
```

- `--system-only`: examina el registro y la compilación XKB sin el diagnóstico de sesión.
- `--no-fail`: imprime los problemas detectados sin devolver un código de error.


El diagnóstico no realiza reparaciones automáticas. Consulta [operaciones](OPERATIONS.md).

## Atajos por perfil (GNOME Wayland, experimental)

La configuración de atajos se guarda en el perfil UOK, no en otra
distribución. Se mantiene el archivo XKB original y el mismo ID publicado.
El backend de GNOME 50 genera grupos auxiliares privados, sin añadirlos al
selector de fuentes y sin modificar el XKB global .

Para actualizar una instalación UOK existente sin reinstalar dependencias:
 
```bash
./install.sh --user-only
uok shortcuts setup
```

El segundo comando habilita explícitamente el puente UOK y retira de la
sesión las extensiones experimentales de grupos de UOK (no elimina sus
perfiles ni modifica otros indicadores). Si solicita reiniciar sesión,
hazlo antes de configurar los atajos. La implementación normal del puente
sigue disponible en GNOME 45–49; el backend de atajos solamente se habilita
en GNOME 50, sujeto a las comprobaciones de compatibilidad.

```bash
uok shortcuts reference dvorak_esprog qwerty
uok shortcuts bind dvorak_esprog Ctrl+H Ctrl+Z --with-shift
uok shortcuts show dvorak_esprog
uok activate dvorak_esprog
```

- Las **teclas físicas** de entrada corresponden a la posición convencional
  QWERTY (por ejemplo, H es la sexta letra de la fila central); la salida es
  una tecla lógica. Las posiciones alfanuméricas se descubren en los códigos
  XKB instalados: normalmente 48 posiciones ISO más AE13 y AB11 (JIS).
  Usa 1–0 para la fila numérica, o identificadores XKB
  como AE01, AC10, BKSL, LSGT, AE13 y AB11. Para destinos de puntuación usa nombres XKB
  como minus, underscore, comma, plus o period.
- `--with-shift` añade o quita ambas combinaciones de una sola vez.
- Referencias: `original`, `qwerty`, `qwertz`, `azerty` y distribuciones instaladas del catálogo XKB. Consulta `uok shortcuts references`.
- El perfil conserva sus símbolos originales y las configuraciones keyd
  heredadas. En GNOME Wayland UOK no aplica keyd.
- Al editar una fuente activa publicada, UOK cambia a otra fuente XKB
  normal previamente configurada. Si no puede verificar una alternativa
  segura, no cambia el perfil. Activa el perfil cuando termines de editarlo.
- Si el perfil aún no está publicado, `uok activate` lo publica y registra
  al seleccionar el perfil, siempre que el backend esté disponible.
- La selección nativa de GNOME también usa los grupos si el puente está
  activo. La ruta CLI comprueba el identificador de la configuración
  compilada; la conmutación asíncrona sigue siendo experimental.

```bash
uok shortcuts remove dvorak_esprog Ctrl+H --with-shift
uok shortcuts show dvorak_esprog > shortcuts.json
uok shortcuts import dvorak_esprog shortcuts.json
uok shortcuts clear dvorak_esprog
```

`clear` elimina toda la configuración de atajos, incluida la referencia.
Las operaciones sobre perfiles ya publicados conservan el ID y la lista de
fuentes. Los cambios incompatibles se rechazan antes de escribir los
archivos. Si GNOME no confirma una publicación actualizada, UOK informa
que se ha guardado, pero que la sesión necesita reiniciarse.

Limitaciones actuales: remapeos de posiciones alfanuméricas XKB a letras,
cifras o signos imprimibles, con los mismos modificadores Ctrl/Alt/Super
y Shift opcional. En un remapeo manual, las letras conservan su pareja de
mayúsculas/minúsculas; un destino no alfabético identifica un símbolo
exacto (por ejemplo, Ctrl+Shift+1 y Ctrl+Shift+exclam son distintos).
AltGr siempre mantiene los símbolos originales. Máximo dos grupos
auxiliares distintos además del perfil y la reserva de GNOME. Las
acciones de escritorio, ejecutar comandos, desactivar atajos individuales
y cambiar los modificadores de salida aún no tienen un backend operativo.
No se promete compatibilidad con otros entornos ni con GNOME 45–49.

## Actualizaciones de usuario

Ejecuta `uok update` sin sudo desde cualquier carpeta. La primera vez usa
`uok update --repo ~/Development/UrOwnKeyboard` si necesitas indicar la ruta.
Se recuerda la ruta tras una instalación correcta. Usa `uok update --check`
para consultar Git y la versión del puente sin instalar ni cambiar de rama.

Esta versión sigue la rama feat/user-xkb-backend del repositorio oficial.
Exige un árbol limpio y avance rápido. Verifica los archivos instalados,
retira módulos obsoletos registrados sin modificaciones y elimina las dos
extensiones de prueba solo si GNOME confirma que están deshabilitadas y sus
archivos coinciden con el repositorio. Conserva los perfiles de prueba.
No actualiza dependencias, servicios ni helpers del sistema. Si falla la
instalación de archivos se intenta restaurar la copia instalada. El repositorio
puede quedar actualizado y puedes repetir el comando. Reinicia la sesión
si GNOME sigue usando una versión anterior.

## Acciones, secuencias y macros

En el editor selecciona una distribución en la barra lateral. Debajo del
teclado encontrarás sus atajos. La barra superior distingue dos operaciones:
- «Editar configuración», disponible para perfiles UOK: «Guardar configuración»
  conserva el ID y guarda el nombre, los símbolos y los atajos pendientes.
  «Guardar atajos» actualiza únicamente los atajos del mismo perfil.
- «Nueva configuración»: el perfil base queda intacto; «Añadir configuración»
  guarda y publica una nueva configuración con sus atajos en una operación.
  No hay botón de guardado de atajos independiente en este modo.
Al cambiar de modo, fuente o cerrar el editor se pide confirmación si hay
cambios de nombre, símbolos o atajos sin guardar; cancelar conserva los borradores.
La edición directa rechaza archivos ajenos, compartidos y dependencias de
otros perfiles, y requiere una sola sección de símbolos XKB.
La CLI admite también `uok import --name N --xkb archivo --shortcuts atajos.json`.
También puedes abrirla directamente con `uok shortcuts edit ID`. El teclado
muestra posiciones del mapa XKB, con etiquetas QWERTY orientativas.
El editor principal y el panel integrado comparten su modelo y actualizan
las filas al cambiar de distribución. Las posiciones adicionales con símbolos
definidos (por ejemplo AE13 y AB11 de JIS) aparecen en sus filas; también
puedes añadir una posición pulsando la tecla física. Un mapa XKB enumera
posiciones posibles, no demuestra qué teclas existen en el dispositivo.
`uok doctor --hardware` muestra las posiciones anunciadas agrupadas por
dispositivo, sin nombres, rutas físicas ni números de serie y sin leer
eventos de entrada. La detección automática del teclado numérico exige
los diez dígitos en un mismo grupo físico (puede ser un teclado externo),
no la suma de varios dispositivos. La geometría continúa siendo orientativa.
Si el controlador anuncia simultáneamente F1–F24, el modo visual muestra
F1–F12 y las posiciones adicionales capturadas que superen la comprobación
de editabilidad. Anunciar todas las posiciones de ISO y JIS no determina
la forma del teclado: las posiciones extra sin símbolos se reservan para
la selección manual o captura física.
La captura lee el mapa activo de X11 en sesiones X11; en Wayland resuelve
los códigos evdev de XKB sin consultar XWayland. Si no puede identificar
el código físico, no lo deduce del carácter escrito. Todavía no se detecta
la geometría exacta del dispositivo ni se admiten remapeos generales de
atajos de función o multimedia. Los atajos del teclado numérico (excepto
Num Lock) admiten destinos imprimibles con Ctrl/Alt/Super y Shift opcional,
sin cambiar los modificadores ni usar AltGr, siempre que dispongan de un
grupo XKB dedicado. Se valida la salida con Num Lock activado y desactivado,
así como la conservación de los demás estados. Si requieren un grupo
condicional compartido, se rechaza la publicación para no alterar Num Lock.
Los borradores previos requieren guardar de nuevo; si el perfil ya está publicado, se actualiza automáticamente.
Fn puede ser una
función del firmware, sin evento XKB propio. Si produce otro código, UOK
detecta su posición cuando el dispositivo la anuncia o se captura en el
editor. Las posiciones de función y multimedia que no admiten una edición
XKB comprobable no se muestran en ninguna de las tres vistas. Antes de
editar una tecla de función o multimedia, UOK comprueba el orden de carga
XKB y que una modificación del perfil no quede sobrescrita por inet(evdev)
ni altere niveles superiores. Además comprueba que las cuatro salidas sean
accesibles con modificadores físicos, no solo que aparezcan en el mapa.
NumLock permanece protegido en el editor. Los operadores numéricos con
un quinto nivel nativo Ctrl+Alt conservan dicho nivel. Sus dos primeros
niveles son Normal y Shift, independientes de NumLock, y se editan por separado.
Los dígitos con dos niveles usan explícitamente el tipo KEYPAD incluso
si se asignan letras. Para añadir AltGr se genera un tipo XKB local que conserva Shift y NumLock
en estados sin AltGr según los niveles y modificadores del mapa original,
y permite ambos niveles adicionales con cualquier estado de NumLock. Se rechazan cambios que alteren estados originales protegidos.
Los perfiles existentes no se migran automáticamente. No se garantiza
equivalencia con mapas propietarios no verificables. No modifica firmware,
controladores ni archivos globales. El zoom de cada vista cambia en pasos del 2,5 % y redimensiona las
teclas existentes sin reconstruirlas. Los controles «Caps» y «Num» del
panel de atajos simulan Caps Lock y Num Lock sin alterar el estado de la
sesión ni la combinación que se está editando. La salida se consulta en
un estado XKB aislado: contempla tipos no convencionales, símbolos de
función y teclado numérico. Si no puede verificarse, el tooltip distingue
el nivel nominal de la salida real. Los remapeos y borradores se muestran
como previsiones, no como prueba de ejecución global.

Las referencias que asignan otro símbolo a la tecla física CAPS (como
Colemak y Neo) generan grupos de referencia aislados con tipos XKB locales
para las posiciones alfanuméricas. La distribución original conserva sus
modificadores. Se comprueban símbolos y modificadores de todas las posiciones alfanuméricas
no sobrescritas en cada estado de referencia antes de publicar. Además se
compara el grupo original compilado con el perfil sin grupos de atajos, en
los 64 estados de modificadores y con/sin NumLock para el teclado numérico:
no se permite alterar la escritura original, AltGr, el teclado numérico
o las funciones del grupo original. Las referencias externas pueden tener
símbolos numéricos distintos mientras está activa una capa de atajos.
Si una posición alfanumérica no tiene símbolo en ningún estado ordinario
de la referencia externa (por ejemplo AE13 o AB11 de JIS en QWERTY),
se conserva el símbolo y los modificadores del mapa original, incluso
en grupos compartidos con remapeos manuales. Un nivel individual sin
símbolo no activa esta sustitución. La previsualización identifica la
posición ausente. Las publicaciones antiguas de Colemak y Neo y las de
grupos compartidos que asignan esas posiciones requieren regeneración.
La validación de una sesión y un dispositivo real sigue siendo necesaria.
Para auditar los mapas instalados sin publicar nada:
`python3 -m uok_backends.references --all-states` (opcionalmente
`--reference es --reference de+neo`). Esta auditoría no certifica
la activación de atajos ni la editabilidad del teclado numérico.
Selecciona la entrada, elige una acción
o escribe una salida y aplica el cambio al borrador. Puedes preparar varias
filas antes de guardar el perfil. En «Opciones» puedes importar, exportar o simular.

```bash
uok shortcuts catalog
uok shortcuts assign dvorak_esprog Ctrl+H undo
uok shortcuts resolve dvorak_esprog Ctrl+H
uok shortcuts sequence dvorak_esprog 'Ctrl+K, Ctrl+C' copy
uok shortcuts macro dvorak_esprog Ctrl+J 'select-all, wait:150, copy'
uok shortcuts remove dvorak_esprog 'Ctrl+K, Ctrl+C'
```

Los nombres de edición se normalizan a combinaciones convencionales.
Por ejemplo, undo y Ctrl+Z coinciden. El comportamiento depende de la
aplicación. Se permite compartir un destino. Para sustituir una entrada
manual usa `--replace`. Los conflictos de prefijo entre entradas manuales
se rechazan. Quitar una regla recupera la referencia automática.

«Simular secuencia…» reconoce pulsaciones en el diálogo con 1,5 segundos
entre pasos. Esc cierra la simulación. Se muestra la salida prevista sin
enviar eventos. Las secuencias, macros, disabled, acciones del escritorio
y remapeos no representables son borradores sin ejecución global. La
referencia subyacente sigue en vigor. Un borrador que sustituye un remapeo
publicado retira ese remapeo. El límite de grupos se comprueba al guardar.
La exportación JSON y show incluyen borradores en formato v2 cuando existen.
El editor admite versiones 1 y 2.


### Referencia y asignaciones

En la pestaña Referencia busca por nombre o identificador, por ejemplo
`es` o `us+colemak`. La marca ✓ indica la referencia elegida. En Personalizados,
«Añadir atajo» crea una excepción. Guarda los cambios con el botón de la barra.
Las variantes disponibles dependen del catálogo XKB del equipo.

«Sin asignar» indica que UOK no conoce ninguna combinación para la acción.
«Desvincular» retira sus reglas manuales y deja actuar a la referencia.
«Bloquear» es una prueba local y no impide que una aplicación reciba el atajo.
Las acciones marcadas «Solo simulación local» no se ejecutan fuera del editor.
Cuando los remapeos con una referencia XKB externa superan los dos grupos
auxiliares, UOK da prioridad a Ctrl para que las aplicaciones que consultan
la letra sin modificadores reciban el destino del atajo. El resto de los
remapeos comparte grupo con la referencia: sus símbolos automáticos se
obtienen de XKB, incluidos Mayús y Bloq Mayús. Por ejemplo, Ctrl+H → Ctrl+Z y Alt+V → Alt+B conservan Ctrl+V y
Alt+H. La combinación con Mayús se asigna por separado o con --with-shift.

Esta opción requiere soporte de evdev.post (libxkbcommon y xkbcli 1.13 o
posteriores). Se comprueban símbolos y modificadores antes de guardar y
al publicar. UOK conserva las reglas ajenas y rechaza la publicación si
entran en conflicto. No se crean más de dos grupos auxiliares. Con la
referencia «Original» se mantiene el límite previo de dos mapas diferentes
de excepciones; el grupo compartido requiere una referencia externa.
Las variantes que no se puedan representar o verificar se rechazan.
Después de actualizar desde una versión anterior, vuelve a publicar los
perfiles con grupos compartidos para regenerar sus variantes y tipos.
