# Guía familiar de Home Radar

Una guía en lenguaje sencillo para mamás y papás. No necesitas saber de redes.
Read in English: [Family guide](../FAMILY_GUIDE.md).

Todo lo que lees aquí describe lo que hace el código de este repositorio. Cuando una
función existe en el motor de Home Radar pero todavía no tiene pantalla en el panel, esta
guía te lo dice. Algunas pantallas aún no están traducidas; en esos casos verás el nombre
en inglés entre paréntesis.

## La idea que debes entender primero

Home Radar protege un dispositivo cuando ese dispositivo le pide a Home Radar que busque
los sitios web (ese servicio de búsqueda se llama DNS). Los bloqueos, la hora de dormir,
las pausas y la búsqueda segura funcionan respondiendo, o negándose a responder, esas
búsquedas. De ahí salen dos cosas:

- Un dispositivo que no usa Home Radar para sus búsquedas no queda filtrado. Mira
  [¿Estoy protegido?](#estoy-protegido-y-configuración-del-dns).
- Home Radar ve los *nombres* de los sitios (por ejemplo `youtube.com`), no las páginas,
  los mensajes ni los videos.

## La calificación de seguridad

Cada dispositivo recibe una puntuación de confianza de 0 a 100, y tu casa recibe una
puntuación general que se muestra como letra (de A+ a F). La puntuación de la casa es el
promedio de tus dispositivos, menos una penalización por alertas abiertas (1 punto por una
alerta informativa, 4 por una advertencia, 10 por una crítica, 35 puntos como máximo). De
90 en adelante es A, 80 es B, 70 es C, 60 es D y menos que eso es F.

Una calificación baja significa "mira esto y lee los motivos", nunca "te hackearon".

**Cómo subirla**

1. **Revisa tus dispositivos.** Un dispositivo que marcas como de confianza gana 15 puntos,
   y si además tiene un historial reciente limpio gana 10 más.
2. **Atiende las alertas abiertas.** Cada advertencia o alerta crítica abierta le baja
   puntos al dispositivo (4 cada una, hasta 20) y también a la casa. Abre la alerta, léela
   y resuélvela.
3. **Arregla lo que encuentren las "Revisiones de seguridad".** Los hallazgos sin resolver
   le cuestan a un dispositivo hasta 25 puntos (12 por cada crítico, 5 por advertencia, 1
   por informativo).
4. **Fíjate en los dispositivos que chocan seguido con sitios bloqueados.** Las solicitudes
   bloqueadas (3 puntos cada una, hasta 25) y las coincidencias con sitios peligrosos
   conocidos (7 cada una, hasta 35) bajan la puntuación. Las búsquedas normales de anuncios
   y rastreadores no cuentan en contra.
5. **Ayuda a Home Radar a identificar los dispositivos.** Un fabricante reconocido (+8), un
   tipo de dispositivo (+7) y una identificación confiable (+5) suman puntos.

Abre cualquier dispositivo y lee "Por qué esta puntuación de confianza" para ver los
motivos exactos. Las puntuaciones se recalculan cada 5 minutos de forma predeterminada.
Más detalles (en inglés): [TRUST_SCORE.md](../TRUST_SCORE.md).

## Revisar dispositivos nuevos

Los dispositivos nuevos aparecen en la página **Dispositivos** marcados como "Por revisar".
Abre uno y usa "Decide sobre este dispositivo":

- **Confiar en este dispositivo** si es tuyo.
- **Bloquear este dispositivo** para cortarle el internet (si usa Home Radar).
- **Restablecer decisión** lo regresa a tu lista de revisión.

¿No sabes qué es? Mira el fabricante, el tipo de dispositivo y los "Sitios web recientes"
en ese mismo panel. Un teléfono que usa una dirección de hardware privada (aleatoria) puede
volver a aparecer como dispositivo nuevo.

## Aprobar antes de dar acceso y pases de invitado

Home Radar puede detener los dispositivos nuevos hasta que tú los apruebes. El ajuste de la
casa tiene tres modos:

| Modo | Qué recibe un dispositivo nuevo |
|---|---|
| `off` (predeterminado) | Acceso normal. Lo revisas cuando quieras. |
| `block` | Ninguna búsqueda de sitios hasta que lo apruebes. |
| `guest_limited` | Acceso limitado de invitado hasta que lo apruebes. En esta versión eso significa que se aplican las reglas del propio dispositivo (pausa, sitios bloqueados, hora de dormir); está previsto un filtro de invitado más estricto. |

Lo que debes saber:

- Viene **apagado**, porque un dispositivo que de pronto se queda sin internet puede dejar
  a la familia sin sus equipos de casa inteligente o de trabajo.
- Al encenderlo solo afecta a los dispositivos que se ven por primera vez **después** de
  encenderlo. Los que ya estaban en tu red, la computadora de Home Radar y tu router nunca
  quedan detenidos.
- Marcar un dispositivo como de confianza lo libera. Volver al modo `off` libera a todos de
  una vez.
- Un **pase de invitado** deja conectarse a un dispositivo en espera por un tiempo fijo, de
  1 hora hasta 168 horas (7 días). Cuando se acaba, el dispositivo vuelve a esperar. Puedes
  terminar el pase antes.
- Recibes una alerta de dispositivo nuevo en espera de aprobación.

**Estado en el panel:** en esta versión todavía no hay interruptor ni botón de pase de
invitado en el panel. La función está en el motor (`/settings/quarantine`,
`/quarantine/devices`, `/devices/{id}/guest-pass`), así que por ahora necesitas a
alguien que sepa usar la API.

## Perfiles de la familia

Un perfil agrupa los dispositivos de una persona para que una regla se aplique a todos.
Cada persona tiene un nombre (hasta 40 caracteres), un emoji y un color opcionales, y un
rol: niño (`kid`), adolescente (`teen`), adulto (`adult`) o invitado (`guest`). Un
dispositivo pertenece a una sola persona a la vez; si lo asignas a otra, se mueve.

El perfil también te da un resumen de "hoy" de esa persona, con un tiempo activo estimado.
Es una estimación: Home Radar cuenta los tramos de 5 minutos del día en que alguno de sus
dispositivos buscó un sitio web, así que la actividad de fondo puede contar de más y una
lectura larga puede contar de menos.

Si quitas un dispositivo de una persona, se le quitan la hora de dormir y la pausa que
venían de esa persona.

**Estado en el panel:** los perfiles están en el motor (`/people`) pero no tienen
pantalla en esta versión. Lo que sí puedes hacer hoy en el panel es poner reglas
dispositivo por dispositivo (siguiente sección).

## Pausar el internet y la hora de dormir

**Hoy en el panel (un dispositivo a la vez)** - abre un dispositivo y ve a "Reglas y hora
de dormir":

- **Acceso a internet**: apágalo para pausar las búsquedas de ese dispositivo hasta que lo
  vuelvas a encender.
- **Hora de dormir**: pon "Inicio de la hora de dormir" y "De nuevo en línea a las" para
  pausar el dispositivo cada noche de forma automática, por ejemplo de 9:00 PM a 7:00 AM.
  El horario puede cruzar la medianoche.
- **Sitios web bloqueados**: una lista separada por comas, solo para ese dispositivo.

La página de Inicio reúne tus horas de dormir en un solo lugar.

**En el motor (por persona o por dispositivo)**

- **Pausas con tiempo**: 15 minutos, 1 hora, "hasta mañana" o "hasta que la reanudes".
  "Hasta mañana" termina a la hora de despertar de la casa (7:00 AM de forma
  predeterminada); una pausa que empieza a las 2 AM termina a las 7 AM de esa misma mañana.
  Las pausas con tiempo terminan solas.
- **Hora de dormir en noches de escuela y de fin de semana**: cada persona puede tener dos
  horarios. Las noches de escuela son las de domingo a jueves; las de fin de semana son
  viernes y sábado. Una noche lleva el nombre del día en que empieza, así que las 2 AM del
  sábado todavía son parte de la noche del viernes. Las horas usan reloj de 24 horas
  (`21:00`) y cada horario necesita inicio y fin.
- Pausar a una persona, o cambiar sus horas de dormir, se copia a todos sus dispositivos y
  queda anotado en el registro de actividad de la casa.

**Límites, con honestidad.** Una pausa detiene las búsquedas nuevas de sitios. Una app que
ya está conectada, o un video que ya se está reproduciendo, puede seguir un rato. Un
teléfono que cambia a datos móviles ya no está en tu red.

## SafeSearch y el Modo restringido de YouTube

Los encuentras en **Configuración**, en la sección Protección.

- **Búsqueda segura en buscadores** oculta resultados explícitos y para adultos. Home Radar
  cubre Google (incluidos los sitios por país, como google.com.mx), Bing y DuckDuckGo.
- **Modo restringido de YouTube** tiene tres niveles: apagado (los videos se reproducen
  como siempre), moderado (oculta la mayoría de los videos para adultos) y estricto (oculta
  más, incluidos algunos temas maduros; es el mejor para niños pequeños).

Los dos vienen apagados y se aplican a todos los dispositivos que usan Home Radar. Puedes
elegir algo distinto para un solo dispositivo en sus detalles. Funciona en cualquier
navegador y app sin instalar nada, porque Home Radar manda al dispositivo a la dirección
"segura" del propio buscador. Si esa dirección segura no responde, el buscador no carga, en
lugar de abrirse sin filtro.

Otros buscadores no están cubiertos, y un dispositivo que se salta las búsquedas de Home
Radar también se salta esto.

## Sitios siempre permitidos y "Revisar un sitio web"

Cuando un sitio no abre, ve a **Tráfico** y usa **Revisar un sitio web**. Escribe la
dirección y Home Radar te dice qué haría y por qué: qué regla coincidió, si está en tu
lista de siempre permitidos, o que nada en Home Radar lo detiene (en ese caso el problema
probablemente es el sitio o tu conexión).

Si está bloqueado, **Permitir este sitio web** lo agrega a tu lista de siempre permitidos:

- Para toda la casa o para un solo dispositivo.
- Para siempre o por un tiempo fijo (de 1 minuto a 1 año).
- Si el sitio está en una lista de sitios conocidos de malware, phishing o estafas, Home
  Radar te avisa y te pide confirmar que entiendes el riesgo. Elige "Mantener bloqueado" a
  menos que estés seguro.
- Algunos bloqueos no se pueden anular con una regla de permitir. Permitir un sitio tampoco
  ayuda a un dispositivo que bloqueaste o que tiene el internet en pausa; quita eso primero.

Revisa o quita entradas en "Sitios siempre permitidos", en **Configuración**. Un cambio
puede tardar un momento en notarse en los dispositivos.

## El correo semanal

Un resumen corto de la semana enviado a un solo buzón: dispositivos nuevos, amenazas
bloqueadas y un consejo. Configúralo en **Configuración**, en "Correo semanal":

1. Escribe la dirección en "Enviar el resumen a" y guarda. Sin dirección, el correo queda
   apagado.
2. Home Radar necesita los datos de tu servidor de correo para poder enviar. Mientras no
   los agregues, el correo semanal está apagado. Usa el correo de prueba para comprobar que
   funcionan.
3. En "Resumen de seguridad" puedes ver lo que diría el correo de esta semana, o enviarlo
   ahora.

Sale cada semana, el domingo a las 6:00 PM hora de la casa, a menos que se cambie el
horario. El mismo resumen aparece en la página de Inicio.

## ¿Estoy protegido? y configuración del DNS

La página **¿Estoy protegido?** (Am I protected?) responde una sola pregunta: ¿cada
dispositivo de verdad está usando Home Radar? Muestra cuántos dispositivos están
protegidos, y **Probar mi protección** (Test my protection) pide un sitio normal y uno que
debería bloquearse, y comprueba las dos respuestas. Tarda unos segundos.

**Configurar la protección** (Set up protection) te da una sola dirección para escribir
como servidor DNS, con un botón para copiarla:

- **La mejor forma: cambia tu router una vez.** Quedan cubiertos todos los dispositivos,
  incluso los que no puedes cambiar tú.
- **O ponlo en un solo dispositivo.** Hay pasos para Windows, Mac, iPhone/iPad, Android,
  Chromebook y consolas de videojuegos.

**Si tu router no te deja cambiar el DNS (Cox Panoramic y otros equipos del proveedor).**
Equipos como el Cox Panoramic Wifi suelen bloquear este ajuste. Tienes tres opciones:

1. Pon el DNS a mano en cada dispositivo. Funciona con cualquier equipo, pero lo haces uno
   por uno.
2. Pon el equipo en modo puente (bridge mode, a veces llamado IP passthrough) y usa tu
   propio router, donde sí puedes poner el DNS. El soporte de Cox te puede ayudar a
   activarlo.
3. Conecta tu propio router al equipo y une tus dispositivos al router nuevo. Eso deja dos
   routers en fila (doble NAT), lo cual está bien para la mayoría de las casas pero puede
   molestar a algunos juegos y servidores caseros.

**Evita que las apps se salten Home Radar** (Configuración). Algunos navegadores y
teléfonos pueden mandar sus búsquedas por una ruta privada que Home Radar no ve. Tres
interruptores cierran esos huecos:

- *Evitar que las apps apaguen el DNS*: les dice a los navegadores y a los dispositivos
  Apple que el DNS privado no está disponible en esta red. Efectos: iCloud Private Relay
  deja de funcionar en casa y Firefox deja de usar su propio DNS cifrado. Viene encendido
  en instalaciones nuevas; apagado después de una actualización hasta que lo enciendas.
- *Bloquear servicios externos de DNS privado*: rechaza servicios públicos de DNS cifrado
  conocidos, como Cloudflare y Google. Viene apagado; algunas apps de privacidad y VPN
  pueden dejar de funcionar.
- *Avisarme cuando un dispositivo intente saltarse Home Radar*: una alerta por dispositivo
  por día. Viene encendido y por sí solo no bloquea nada.

Para deshacer el cambio de DNS más adelante, mira [INSTALL.md](../INSTALL.md). Si hay
problemas: [TROUBLESHOOTING.md](../TROUBLESHOOTING.md) (ambos en inglés).

## Salud del internet

La página **Salud del internet** (Internet health) te dice si el problema es tu internet o
es otra cosa. Muestra uno de estos estados: funciona, lento o poco confiable, o caído.
Debajo hay tres revisiones:

- **Tu router**: ¿está respondiendo?
- **Búsquedas de sitios**: ¿se están encontrando los nombres de los sitios? Si no, las
  páginas no cargan aunque haya conexión.
- **Conexión web**: ¿funcionó una conexión segura de prueba? Si no, tu proveedor de
  internet puede estar fallando.

También ves qué parte del tiempo tuviste internet, la velocidad típica de búsqueda y una
lista de cortes y momentos lentos. Un corte solo se registra después de dos revisiones
malas seguidas, así que un tropiezo aislado no cuenta.

La **revisión del router** (Router checkup), en la misma página, busca en tu router puertas
abiertas que un extraño en internet podría usar, como una página de inicio de sesión sin
cifrado o puertos abiertos para dispositivos. Puede tardar hasta un minuto.

## Controles de privacidad

La página **Privacidad** tiene dos partes.

**¿Quién te rastrea?** (Who's tracking you?) muestra las empresas de publicidad y analítica
con las que se comunican tus dispositivos y cuántas de esas solicitudes bloqueó Home Radar.

**Tus datos** (Your data) cubre lo que guarda el propio Home Radar:

- **Conexiones externas**: cada servicio externo con el que habla Home Radar, qué envía,
  cómo apagarlo y qué no envía nunca.
- **Cuánto tiempo guardar el historial**: búsquedas de sitios (30 días de forma
  predeterminada), alertas (180 días) y revisiones de internet (14 días). Cambia el número
  de días o elige el valor recomendado. El historial más viejo se borra solo cada noche.
- **Descargar mis datos**: una copia de todo lo guardado (dispositivos, alertas, búsquedas
  de sitios y configuración) en JSON o como hojas de cálculo en un ZIP. Nunca se incluyen
  contraseñas ni claves.
- **Borrar historial**: elige qué borrar (búsquedas de sitios, alertas, eventos de
  dispositivos, revisiones de internet), revisa y confirma. La confirmación caduca, y una
  caducada no borra nada. Tus dispositivos y tu configuración no se tocan.

Una nota para las familias: el historial de búsquedas muestra qué sitios visitó cada
dispositivo. Vale la pena hablarlo abiertamente con los hijos mayores, y acortar el
historial es una decisión razonable.

## Respuestas rápidas

- **Un sitio no abre.** Tráfico y luego "Revisar un sitio web".
- **Un dispositivo ignora las reglas.** Mira "¿Estoy protegido?" y luego los interruptores
  de "Evita que las apps se salten Home Radar". Un teléfono con datos móviles está fuera de
  tu red.
- **Bajó la calificación.** Abre la página de Alertas y cualquier dispositivo "Por
  revisar".
- **Todo está sin conexión.** Revisa primero la Salud del internet.
