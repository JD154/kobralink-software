# KobraLink en español

## TL;DR

KobraLink te permite usar KlipperScreen con la pantalla y la perilla originales de la **Anycubic Kobra Go**. El cable de la pantalla se conecta al adaptador con la **ESP32-S2 Mini**. La placa de la impresora conserva su conexión habitual con Klipper.

1. **El host Linux ejecuta KlipperScreen** en una pantalla virtual de 480 × 360. KobraLink adapta los menús, reduce la imagen a 320 × 240 y envía por Wi-Fi las zonas que cambian.
2. **La S2 controla el LCD** por SPI. El [perfil de la Kobra Go](../firmware/include/profiles/kobra_go.h) define los pines, la secuencia de inicio y la orientación de la imagen.
3. **La perilla permite navegar sin pantalla táctil.** La S2 envía los giros y las pulsaciones al host. Gira para resaltar una opción y pulsa para elegirla.

El proyecto se inspiró en [Esp32TFTVNC de DakillerV](https://github.com/DakillerV/Esp32TFTVNC). KobraLink usa un protocolo bidireccional propio, así que no necesitas un servidor VNC.

## Cómo se conecta la S2

**Durante el emparejamiento**, el instalador crea una clave e inicia `kobralink.service`. Desde el PC conectado a la S2 por USB, `tools/flash.py` obtiene la clave por SSH y la guarda en la S2 junto con los datos del Wi-Fi, la IP del servicio y el puerto TCP `47652`.

**En cada arranque**, la S2 se conecta al Wi-Fi de 2,4 GHz, abre la conexión con el servicio y se autentica con la clave. Si se corta el enlace, vuelve a intentarlo automáticamente. Puedes alimentarla con un cargador USB. El host puede usar Ethernet o Wi-Fi.

Usa la misma IP privada y estable en el instalador y en `--server`. En un LXC con red en modo puente, usa la IP del contenedor. En una Raspberry Pi, usa la IP de la Pi. KlipperScreen se comunica con Moonraker localmente en `127.0.0.1:7125`.

## Instalación y uso

El [instalador interactivo](../kobralink.py) está en inglés. Extrae la misma versión en el host Linux y en el equipo que usarás para el USB. Desde la carpeta del proyecto, ejecuta `python3 kobralink.py` en Linux o macOS, o `python kobralink.py` en Windows.

| Paso | Equipo | Opción |
|---|---|---|
| Instalar el servicio y elegir el perfil | Host Linux, sin sudo | **1 · Install host service** |
| Compilar sin tocar la S2 | Equipo USB | **3 → 1 · Build and check only** |
| Emparejar y grabar la S2 | Equipo USB | **3 → 2 · Build, pair and flash** |
| Comprobar el enlace | Cualquiera, por SSH si es remoto | **4 · Test connection** |

Para el USB usa Python 3.11–3.13. El menú ofrece instalar PlatformIO en un entorno aislado. Comprueba el puerto antes de escribir `FLASH`. Al terminar, la opción **4** comprueba si la S2 confirmó una imagen durante la sesión actual. Comprueba también que veas el menú y que la perilla responda.

En Linux, **2** cambia el perfil y **5** actualiza el servicio desde la versión que hayas descargado. **6** desinstala el servicio tras escribir `UNINSTALL` y guarda una copia privada con la clave de emparejamiento. Consulta la [guía del instalador](setup.md#interactive-setup) para los detalles.

### Requisitos y comandos manuales

1. Sigue la [guía de montaje de KobraLink Hardware](https://github.com/JD154/kobralink-hardware/blob/main/MONTAJE.md) y compara la [tabla de conexiones](https://github.com/JD154/kobralink-hardware/blob/main/wiring/pinout.md) con el [perfil del firmware](../firmware/README.md). La versión V1.4 se probó con una LOLIN S2 Mini y la pantalla `LCD_2.4_V0.0.4` de la Kobra Go.
2. Sigue la [instalación en Linux](setup.md#1-linux-host). Usa `standard` para una impresora convencional o `afc4` para cuatro canales AFC con nombres `lane1` a `lane4`.
3. En el PC conectado a la S2, sigue la [preparación por USB](setup.md#2-usb-workstation). La opción `--check` compila sin escribir en la placa. La carga completa sustituye el firmware anterior. No conectes la placa de control de la impresora a este cable.
4. Para uso diario, gira para elegir, pulsa para entrar y mantén pulsado durante 0,75 s para volver al inicio. **Macros → Edit favorites** permite fijar accesos sin ejecutar órdenes.

## AFC

Con el perfil `afc4` y la impresora en reposo, abre **AFC → Lane → Material**. El subrayado indica el material actual. Elige uno de los 12 tipos, revisa el cambio y pulsa **Save**. AFC puede ajustar la densidad del filamento y emplear el material en operaciones posteriores. El color se edita por separado.

Si falta referenciar algún eje, **Load**, **Change** y **Unload** ofrecen **Home All**. Con el cabezal vacío, elige **Load** en un lane con filamento. Con filamento en el cabezal, elige **Unload** en el lane activo o **Change** en el de destino. Al confirmar **Home All**, solo se ejecuta el homing. Cuando Klipper confirme los tres ejes y AFC esté listo, vuelve a pulsar la acción seleccionada y confirma el movimiento del filamento. **Eject** conserva su flujo habitual.

## Luces WLED

Abre **More → Lights** o, durante una impresión, **Adjust → Lights**. **Brightness** ajusta el brillo general. Dentro de una zona, el porcentaje se aplica sobre ese nivel general. El brillo cambia en vivo mientras giras la perilla. Pulsa para conservar el nivel y salir. Para recuperar el brillo inicial, gira una muesca más al llegar al 1 % o al 100 % y pulsa la flecha. WLED puede mostrar **Custom** tras el ajuste. **Color** sustituye el efecto de la zona por un color fijo. Puedes recuperar una escena desde **Presets**. Consulta los [requisitos de WLED](controls.md#wled-lights).

## Archivos de impresión

Al terminar o cancelar una impresión verás el modelo, el tiempo transcurrido, el filamento usado y la temperatura actual de la cama. **Home** queda seleccionado por defecto. Despeja la cama antes de repetir la pieza. **Reprint** comprueba el archivo y abre la revisión habitual, incluida la asignación de carriles si usas AFC. Para iniciar la impresión debes confirmar.

**Print → Recent prints** muestra hasta 20 archivos distintos entre los últimos 100 trabajos de Moonraker. Aparecen primero las impresiones que terminaron correctamente hace menos tiempo, sin importar cuándo subiste el archivo. Se omiten los archivos eliminados o con cambios detectados en sus metadatos. Si el historial está vacío o no responde, puedes entrar en **All files**.

**Print → All files** sincroniza la carpeta al abrirla y cada cinco segundos mientras la lista esté visible. Los avisos de Moonraker permiten ver los cambios antes. Se conserva el orden que hayas elegido. Si estás navegando, se mantiene seleccionado el mismo archivo cuando sea posible.

## Ajuste Z

En **Move → Z offset**, si faltan ejes por referenciar, pulsa **Home All**, despeja la cama y el recorrido, gira hasta **Home All** y confirma. Al completar X, Y y Z vuelven los pasos de ajuste. El homing por sí solo no aplica ningún paso. Durante una impresión puedes ajustar desde **Adjust → Z offset**. Un paso negativo acerca la boquilla a la cama. Los pasos de 0,025 y 0,050 mm requieren otra pulsación.

Con una superficie activa de klipper-macros, los ajustes normales se guardan automáticamente en esa superficie. **Save** abre la revisión de calibración. **Keep** deja el ajuste como está. **Save & restart** lo incorpora a la calibración y reinicia Klipper. En la configuración compatible de una sola superficie, el ajuste de la superficie pasa a cero y su referencia se actualiza para evitar aplicar la corrección dos veces. Guarda solo con la impresora en reposo y los calentadores apagados. Si se interrumpe el guardado, comprueba la sonda, la superficie y los cambios pendientes en Mainsail antes de volver a imprimir.

## Temperatura

En **Temperature**, pulsa **Nozzle** o **Bed** y gira para ajustar **New target**. El giro lento cambia 1 °C por muesca. El giro rápido sostenido acelera el ajuste. Haz una pausa breve o invierte el giro para volver al ajuste fino. Pulsa una vez para aplicar el valor. Para apagar el calentador, baja hasta **Off** y pulsa. Mantén pulsado para cancelar y volver al inicio o a la pantalla de impresión. Durante una impresión, entra por **Adjust → Temperature**. **More** conserva los teclados avanzados.

## Ventiladores

En **More → Fan** o **Adjust → Fan** durante una impresión, pulsa **Part Fan** o el ventilador manual que quieras ajustar. Gira para cambiar **New speed** entre 0 y 100 %. Cada muesca cambia un punto porcentual o cinco si mantienes el giro rápido. Pulsa para aplicar o mantén pulsado para cancelar. Si hay un solo ventilador manual, **Off** y **Max** abren el ajuste en 0 % y 100 %. Los ventiladores **Auto** solo muestran su estado. Una orden posterior del archivo de impresión puede volver a cambiar la velocidad.

## Nivelación

En **More → Bed level**, las esquinas traseras aparecen arriba. Selecciona un tornillo y pulsa para ver el sentido de giro, los grados y la altura Z. Gira para comparar tornillos y pulsa para volver. Deja **Reference** sin tocar. El ámbar señala ajustes de 6 minutos de reloj o más. Una vuelta completa equivale a 60 minutos. Tras ajustar los tornillos, despeja la cama y confirma **Measure again** para actualizar el mapa. **Tools** agrupa los movimientos manuales y **Disable motors**.

## Malla de la cama

En **More → Bed mesh**, el azul indica los puntos más bajos y el ámbar los más altos de la malla mostrada. **Range** es la diferencia entre ambos en milímetros. La cuadrícula se amplía para aprovechar la pantalla. Revisa los límites X/Y para saber qué zona se midió. En **Inspect**, gira para consultar las coordenadas y la altura de cada punto. Pulsa para volver. **Profiles → nombre → Preview** permite consultar otro perfil sin activarlo. **Calibrate** solicita confirmación antes de medir.

## Compatibilidad

Probamos el firmware V1.4 y la interfaz en inglés en una **Anycubic Kobra Go modificada**. Klipper y KobraLink se ejecutaban en un contenedor LXC con Debian en una mini PC con Proxmox. La **BTT SKR Pico** estaba conectada por USB. Se conservaron la pantalla y la perilla originales. En esta prueba no se usaron la placa madre original de Anycubic ni una Raspberry Pi.

KobraLink se comunica con la impresora a través de Moonraker y con la pantalla por Wi-Fi. Por eso el servicio es independiente de la SKR Pico, de LXC y de los GPIO del host. Una Raspberry Pi con Raspberry Pi OS (Raspbian) es otra opción si cumple los [requisitos del servicio](setup.md#1-linux-host). Aún falta probar la instalación en un segundo equipo, incluida la Raspberry Pi.

El repositorio usa su propia carpeta y clave de enlace. Si ya utilizas la instalación original de desarrollo, evita instalar ambos servicios en el mismo puerto. No es necesario migrar tu equipo para colaborar.

Para proponer otra pantalla, documenta la revisión, la orientación del conector y las pruebas realizadas. Consulta la [guía de adaptación](porting.md).
