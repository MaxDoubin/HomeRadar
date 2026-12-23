# Solución de problemas

Aquí están los problemas que dejan a la casa sin sitios web, en español. Los demás temas
(instalación, puertos, listas de bloqueo) están en la
[página en inglés](../TROUBLESHOOTING.md). También puedes leer la
[guía familiar](GUIA_FAMILIAR.md).

## No se abre ningún sitio web en casa

Si tienes la **tarjeta de rescate** en el refrigerador, sigue sus pasos. Si no la tienes:

1. Revisa que la computadora de Home Radar esté encendida y conectada. Si estaba apagada,
   enciéndela y espera cinco minutos.
2. Abre Home Radar con la dirección de siempre, por ejemplo `http://192.168.1.50:8000`.
   - **No se abre:** probablemente la causa sea Home Radar. Sigue con el paso 3.
   - **Te pide un código de seis dígitos:** Home Radar está encendido, pero ese teléfono
     nunca se vinculó. Usa uno que ya tenga Home Radar, o reinicia el router, espera cinco
     minutos y sigue con el paso 3 si los sitios web siguen sin abrirse.
   - **Se abre, y Salud del internet dice que tu internet está caído:** no es Home Radar.
     Reinicia el router y, si no se arregla, llama a tu compañía de internet.
   - **Se abre y dice que tu internet funciona:** si los sitios web siguen sin abrirse,
     sigue con el paso 3.
3. Deja el router como estaba. En un navegador, escribe la dirección del router (muchas
   veces `192.168.0.1` o `192.168.1.1`) e inicia sesión. La dirección y la contraseña suelen
   estar en una etiqueta del router. Busca la configuración de DNS, que suele estar en
   Internet, WAN, LAN o DHCP, y vuelve a poner el valor que tenías antes. Si no lo anotaste,
   elige **Automático** o deja las casillas vacías. La página del router se abre aunque no
   haya internet. Si no se abre, desenchufa el router, vuelve a enchufarlo y espera cinco
   minutos.
4. Guarda y luego apaga y enciende el Wi-Fi en cada dispositivo.

Si cambiaste el DNS en dispositivos sueltos y no en el router, vuelve a ponerlo en
**Automático** en cada uno.

Los sitios web se abren de nuevo, pero Home Radar no bloquea nada hasta que lo configures
otra vez.

**Prepárate antes.** En la página Protección, elige **Abrir la tarjeta de rescate** e
imprímela. Es una sola página, en español o en inglés, con los pasos para el router y para
cada tipo de dispositivo. Hazlo antes de cambiar el router y anota en ella el DNS anterior.

## Tu Mac no le da permiso a Home Radar

Desde macOS 15, una Mac pregunta antes de dejar que una app se comunique con los dispositivos
de la casa. Si alguien eligió **No permitir**, o nadie vio la pregunta, Home Radar no puede
buscar tus dispositivos y quizá tampoco pueda responderles. Entonces Inicio y la página
Protección dicen **Tu Mac no le da permiso a Home Radar**.

1. En la Mac donde funciona Home Radar, abre el menú Apple y elige **Configuración del Sistema**.
2. Elige **Privacidad y seguridad** y luego **Red local**.
3. Activa Home Radar.
4. En la página Protección presiona **Revisar de nuevo**, o solo espera: Home Radar vuelve a
   revisar cada 15 segundos y el mensaje desaparece solo.

- **Home Radar no está en la lista, o el interruptor está activado y nada cambia:** cierra Home
  Radar por completo, vuelve a abrirlo y elige **Permitir** cuando tu Mac te pregunte. No basta
  con cerrar la ventana: con Home Radar al frente, mantén presionada la tecla Comando (⌘) y
  presiona **Q**.
- **Los sitios web no se abren en casa en este momento:** vuelve a poner el DNS de tu router en
  automático hasta que esto quede resuelto. La tarjeta de rescate tiene los pasos.
- **Después de una actualización:** la app no está firmada con un certificado de pago de Apple,
  así que tu Mac puede volver a preguntar. Elige **Permitir** otra vez.

**Cómo lo sabe Home Radar.** macOS no lo dice. Después de cada escaneo, Home Radar envía un
mensaje vacío a tu router. Solo avisa cuando la Mac lo rechaza dos veces, con dos segundos de
diferencia, aunque la propia Mac sabe que el router está ahí. Si algo no está claro, por ejemplo
mientras usas una VPN, no dice nada. Si usas en tu Mac una app de firewall que bloquea a Home
Radar, también puede aparecer el mensaje; en ese caso, permite Home Radar en esa app.

Esto nunca pasa con macOS 14 o anterior, ni cuando Home Radar se inicia desde Terminal o como
servicio del sistema.

## «La dirección de Home Radar cambió»

Tu router envía todos los dispositivos a una sola dirección: la que tenía esta computadora
cuando configuraste todo. Muchos routers solo prestan las direcciones por un tiempo, así
que después de un corte de luz o de cambiar el router, la computadora puede volver con
otra. Entonces los dispositivos siguen preguntando en la dirección anterior y no se abre
ningún sitio web, aunque el internet funcione.

Home Radar revisa su propia dirección más o menos cada minuto. Cuando dos revisiones
seguidas coinciden, crea una sola alerta crítica, y la página Protección te muestra la
dirección anterior, la nueva y qué hacer:

1. Abre la página de configuración de tu router e inicia sesión.
2. Busca el servidor DNS con la dirección anterior y cámbialo por la nueva. Si lo
   configuraste dispositivo por dispositivo, cámbialo en cada uno.
3. Guarda y luego apaga y enciende el Wi-Fi en todos tus dispositivos.
4. En la página Protección, presiona **Sí, ya lo cambié**. La alerta se cierra, y la página
   dice **Esperando a tus dispositivos** hasta que el primero consulte en la dirección nueva.
   Si ninguno lo hace en diez minutos, vuelve a mostrar los pasos del router.
5. Imprime de nuevo la tarjeta de rescate: la del refrigerador tiene la dirección anterior.

Si la computadora vuelve a su dirección anterior, la alerta se cierra sola. **Probar mi
protección** no la cierra: esa prueba se hace dentro de la computadora, así que puede salir
bien aunque el router siga apuntando a otro lugar.

¿No puedes abrir Home Radar en la dirección anterior? Prueba con la nueva (aparece en la
lista de dispositivos de tu router) o usa una pantalla conectada a la computadora de Home
Radar.

### Para que no vuelva a pasar

Abre Protección, luego **Configura la protección** y busca **Conserva esta dirección**:

- En el router, busca «Reserva de dirección», «Reserva DHCP» o «Asignación estática».
  Elige la computadora de Home Radar, o escribe la dirección física (MAC) que muestra la
  guía, y guarda. Después presiona **Ya la reservé**. Home Radar no puede ver una reserva,
  así que confía en lo que le dices y quita la marca verde si la dirección cambia de todos
  modos.
- Si tu router no puede hacerlo, pon una dirección fija en la configuración de red de la
  computadora, con la dirección, la máscara de subred y la dirección del router que muestra
  la guía. Home Radar no puede cambiar su propia dirección.

### Cuándo no hay alerta

Una VPN, o un cable conectado además del Wi-Fi, no cuenta como cambio mientras la
computadora conserve su dirección. Tampoco cuenta que la computadora duerma, que no haya
red o que el router se esté reiniciando. Si la computadora está en otra red, por ejemplo una
laptop fuera de casa, el mensaje dice que no cambies nada y deja cerrados los pasos del
router. La casa de un amigo puede usar el mismo rango de direcciones que la tuya, y entonces
Home Radar no puede notar la diferencia. Si la laptop está fuera de casa, tampoco cambies
nada.

### Cable y Wi-Fi a la vez

En ese caso la computadora tiene dos direcciones, y Home Radar no puede ver cuál tiene tu
router. La página Protección te lo pregunta. Mira el servidor DNS en tu router y elige el
mismo, y la revisión vigilará esa dirección.

### Dónde la revisión tiene límites

- **Docker en modo puente** (también Docker Desktop en Mac y Windows): el contenedor no
  puede ver la dirección de la computadora, y la página lo dice. Reserva la dirección de la
  computadora que ejecuta Docker. En Linux, con la red del host, la revisión funciona
  normalmente. Docker Desktop ejecuta los contenedores en su propia máquina virtual, así que
  ahí la red del host no ayuda.
- **Windows y Mac:** Home Radar ve la dirección, pero no sabe si es fija ni cuál es la
  dirección física, así que siempre sugiere una reserva.
- **Modo de demostración:** no se revisa nada y las direcciones que ves son inventadas.

## Algunos dispositivos se saltan Home Radar por IPv6

Algunos routers también les dan a los dispositivos un servidor de nombres por IPv6, un tipo
más nuevo de dirección que se escribe con dos puntos (como `fe80::1`). Un dispositivo que lo
use puede consultar sitios web sin pasar por Home Radar. Si la computadora de Home Radar
recibió un servidor así, **Conserva esta dirección** lo menciona. Es una posibilidad, no
algo comprobado.

- **Cómo saberlo:** después de cambiar el router, un dispositivo sigue apareciendo como
  «Todavía no» en la página Protección, y los detalles de su Wi-Fi muestran una dirección
  DNS con dos puntos.
- **Qué hacer:** en el router, busca «DNS IPv6», «DNSv6» o «RDNSS» y desactívalo. Si no
  existe ese ajuste, desactivar IPv6 en el router funciona en la mayoría de las casas.
