# Guía familiar de Home Radar

Una guía en lenguaje sencillo para mamás y papás. No necesitas saber de redes.
Read in English: [Family guide](../FAMILY_GUIDE.md).

Todo lo que lees aquí describe lo que hace el código de este repositorio. Cuando una
función existe en el motor de Home Radar pero no tiene pantalla en el panel, esta guía te
lo dice en una línea que empieza con "Estado en el panel". En la versión 2.0 eso pasa con
una sola cosa: los interruptores de tipos de sitios web.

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

**Cada dispositivo tiene una puntuación de salud de 0 a 100.** Todos empiezan en 100, y
solo se restan puntos por un problema concreto que puedes atender:

| Lo que vio Home Radar (últimas 24 horas, o sigue abierto) | Puntos que resta |
|---|---|
| Intentó entrar a un sitio conocido de malware o phishing y fue bloqueado | 3 cada vez, hasta 25 |
| Entró a un sitio que la inteligencia de amenazas señala | 7 cada vez, hasta 35 |
| Contactó más de 150 sitios distintos en un día | 10 |
| Una advertencia o alerta crítica abierta sobre el dispositivo | 10 cada una, hasta 30 |
| Se comporta distinto a como suele hacerlo en un día normal | 10 |
| Un hallazgo abierto de "Revisiones de seguridad" (un servicio riesgoso expuesto) | 12 si es crítico, 5 si es advertencia, hasta 25 |

Los anuncios y rastreadores bloqueados, la hora de dormir, las pausas y los sitios que tú
bloqueaste nunca bajan la puntuación. Si confías o no en un dispositivo se muestra como su
estado (de confianza, necesita atención, sin revisar, bloqueado) y no cambia el número.

**Tu casa tiene una sola calificación, de A+ a F.** Es una puntuación sobre 100 formada por
seis partes:

| Parte | Puntos | Recibes todos los puntos cuando |
|---|---|---|
| Dispositivos revisados | 30 | Marcaste cada dispositivo como de confianza o bloqueado |
| Amenazas abiertas | 25 | No hay advertencias ni alertas críticas esperando (12 menos por cada crítica, 3 por advertencia, 10 como máximo por advertencias) |
| Servicios riesgosos | 15 | No hay hallazgos abiertos de "Revisiones de seguridad" (6 menos por cada crítico, 2 por advertencia) |
| Fabricantes con fallas conocidas | 10 | Ningún fabricante de tus dispositivos tiene fallas explotadas activamente en el catálogo del gobierno de EE. UU. (3 menos por dispositivo) |
| Filtrado de sitios web | 12 | Tus dispositivos de verdad usan Home Radar para sus búsquedas |
| Listas de bloqueo | 8 | Hay una lista cargada y se actualizó en los últimos 14 días |

De 97 en adelante es A+, 90 es A, 80 es B, 70 es C, 60 es D y menos que eso es F. El panel
muestra la misma puntuación con una letra más fina (por ejemplo B+ desde 87, A- de 90 a
92). Hasta que revises tu primer dispositivo, y mientras no haya nada mal, el motor de Home
Radar reporta la casa como "empezando" en lugar de calificarla.

Algunas cosas que son a propósito:

- Los anuncios y rastreadores nunca bajan la calificación, por muchos que se bloqueen.
- Un dispositivo que bloqueaste nunca te cuesta puntos. Bloquear a un intruso solo ayuda.
- "Nuevo dispositivo conectado" es una invitación a revisarlo, no una amenaza.
- Muchas advertencias pequeñas no pueden pesar más que una amenaza real.

Una calificación baja significa "mira esto y lee los motivos", nunca "te hackearon".

**Cómo subirla**

1. **Revisa tus dispositivos.** Es la parte más grande. Abre cada uno y elige "Confiar en
   este dispositivo" o "Bloquear este dispositivo".
2. **Atiende las alertas abiertas.** Abre la alerta, lee el consejo y resuélvela.
3. **Arregla lo que encuentren las "Revisiones de seguridad".**
4. **Asegúrate de que los dispositivos usen Home Radar.** Mira
   [¿Estoy protegido?](#estoy-protegido-y-configuración-del-dns).
5. **Mantén al día las listas de bloqueo.** Si las listas no se actualizan en dos semanas,
   revisa la conexión a internet de la computadora de Home Radar.

Abre cualquier dispositivo y lee "Por qué esta puntuación de confianza" para ver sus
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

**Dónde está:** en **Configuración**, sección Protección, en "Aprobación de dispositivos
nuevos". Las tres opciones aparecen como "Dejar que los dispositivos nuevos se conecten de
inmediato" (`off`), "Retener los dispositivos nuevos hasta que yo los apruebe" (`block`) y
"Dejar que se conecten y pedirme que los revise" (`guest_limited`). Ahí mismo se listan
los dispositivos en espera, con botones para **aprobar**, **bloquear** y dar un pase de
invitado de 1 hora, 4 horas o 1 día. La alerta de dispositivo nuevo en espera también trae
sus propios botones de aprobar y bloquear. Los pases de otra duración, hasta 7 días, se
pueden poner con la API (`/devices/{id}/guest-pass`).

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

**Dónde está:** en la página **Familia** (en **Más** si usas el teléfono). Agrega a una
persona, elige sus dispositivos y usa los controles de pausa y hora de dormir que se
explican en la siguiente sección.

## Pausar el internet y la hora de dormir

**En el panel (un dispositivo a la vez)** - abre un dispositivo y ve a "Reglas y hora de
dormir":

- **Acceso a internet**: apágalo para pausar las búsquedas de ese dispositivo hasta que lo
  vuelvas a encender.
- **Hora de dormir**: pon "Inicio de la hora de dormir" y "De nuevo en línea a las" para
  pausar el dispositivo cada noche de forma automática, por ejemplo de 9:00 PM a 7:00 AM.
  El horario puede cruzar la medianoche.
- **Sitios web bloqueados**: una lista separada por comas, solo para ese dispositivo.

La página de Inicio reúne tus horas de dormir en un solo lugar.

**En la página Familia (una persona, todos sus dispositivos)**

- **Pausas con tiempo**: 15 minutos, 1 hora, "Hasta mañana" o "Hasta que yo lo reanude".
  "Hasta mañana" termina a la hora de despertar de la casa (7:00 AM mientras no la cambies
  en "Reloj del hogar", en Configuración); una pausa que empieza a las 2 AM termina a las
  7 AM de esa misma mañana. Las pausas con tiempo terminan solas.
- **Hora de dormir en noches de escuela y de fin de semana**: cada persona puede tener dos
  horarios. Las noches de escuela son las de domingo a jueves; las de fin de semana son
  viernes y sábado. Una noche lleva el nombre del día en que empieza, así que las 2 AM del
  sábado todavía son parte de la noche del viernes. Las horas usan reloj de 24 horas
  (`21:00`) y cada horario necesita inicio y fin.
- Pausar a una persona, o cambiar sus horas de dormir, se copia a todos sus dispositivos y
  queda anotado en el registro de actividad de la casa.
- Las horas de dormir y las pausas siguen el reloj del hogar. Pon tu zona horaria en "Reloj
  del hogar", en Configuración, sobre todo si Home Radar corre en Docker, que de otro modo
  usa la hora UTC.

**Límites, con honestidad.** Una pausa detiene las búsquedas nuevas de sitios. Una app que
ya está conectada, o un video que ya se está reproduciendo, puede seguir un rato. Un
teléfono que cambia a datos móviles ya no está en tu red.

## Ayuda siempre disponible

Un niño o una niña en apuros debe poder llegar a la ayuda aunque su teléfono esté en pausa,
en hora de dormir o con filtros. Por eso una lista corta de nombres siempre funciona: la
línea de crisis 988, Crisis Text Line, ayuda por violencia en casa o en el noviazgo, abuso
infantil, agresión sexual, menores que se fueron de casa o desaparecidos, apoyo para jóvenes
LGBTQ, trata de personas, control de envenenamientos, veteranos, 911.gov, Nevada 211 y
SafeVoice, y los nombres que usan los teléfonos para las llamadas por Wi-Fi. La lista
completa, con teléfonos y opciones en español, está en **Configuración**, en "Siempre
disponible".

**Ayuda en español que pudimos confirmar**

- **988**: llama y oprime 2, o envía AYUDA por mensaje de texto al 988.
- **Crisis Text Line**: envía HOLA por mensaje de texto al 741741.
- **Salud mental, drogas o alcohol (SAMHSA)**: 1-800-662-4357.
- **Violencia doméstica**: 1-800-799-7233, o espanol.thehotline.org.
- **Abuso en el noviazgo**: 1-866-331-9474, o espanol.loveisrespect.org.
- **Abuso infantil (Childhelp)**: 1-800-422-4453.
- **Agresión sexual (RAINN)**: 1-800-656-4673, o rainn.org/es.
- **Menores desaparecidos o explotados (NCMEC)**: 1-800-843-5678.
- **Personas trans (Trans Lifeline)**: 1-877-565-8860 y oprime 2; de lunes a viernes, de
  10 a.m. a 6 p.m., hora del Pacífico.
- **Trata de personas**: 1-888-373-7888.
- **Envenenamientos**: 1-800-222-1222; pide que te atiendan en español.
- **Veteranos**: veteranscrisisline.net/es.
- **Nevada 211**: llama al 211 y elige español; de lunes a viernes, de 9 a.m. a 9 p.m.
- **SafeVoice (seguridad escolar en Nevada)**: el formulario de safevoicenv.org tiene versión
  en español.

En StrongHearts, National Runaway Safeline y The Trevor Project no pudimos confirmar
atención en español.

**No se puede desactivar.** A veces, quien maneja la red de la casa es la persona de la que
alguien necesita protegerse. Todas las familias tienen la misma lista y nadie puede
acortarla.

**Nunca se anota.** Estas visitas no aparecen en Tráfico, en las alertas, en "Qué pasó", en
el correo semanal ni en la descarga de tus datos. Te lo decimos con claridad para que no sea
una sorpresa: si no ves nada, no significa que no haya pasado nada. La mejor protección es
que tus hijos sepan que pueden hablar contigo. Cuéntales a todos en casa que esto funciona.

**Límites, con honestidad**

- Puede que no cubra todos los servicios ni todas las ventanas de chat. Algunos chats
  funcionan en el sistema de otra empresa, que sigue tus reglas normales. Llamar o enviar un
  mensaje de texto es lo más seguro.
- El historial del navegador y tu proveedor de internet todavía pueden mostrar una visita, y
  las partes de una página de ayuda que vienen de otras empresas se registran como siempre.
  Las copias de seguridad hechas antes de actualizar pueden conservar visitas anteriores.
- Los datos móviles también sirven, sin tu Wi-Fi.
- Un sitio de ayuda que llegue a la lista de sitios conocidos de malware y phishing queda
  bloqueado. Configuración muestra cuáles están en esa lista. No puede mostrar todos los
  casos: si un sitio de ayuda no abre, llama o envía un mensaje de texto. Los teléfonos
  siguen funcionando.
- Un dispositivo que bloqueaste, o que todavía espera aprobación, solo puede usar las
  llamadas por Wi-Fi, para que un teléfono aún pueda llamar al 911. Con el acceso limitado
  de invitado también llega a los sitios de ayuda.
- 911.gov solo explica cómo funciona el 911. En una emergencia, llama al 911.

## Bloquear tipos de sitios web

Home Radar ordena los sitios bloqueados por categorías, para que decidas por tipo y no
sitio por sitio.

| Categoría | Al empezar | Qué cubre |
|---|---|---|
| Malware y phishing | Siempre encendida, no se puede apagar | Sitios conocidos por propagar virus o robar contraseñas |
| Anuncios y rastreadores | Encendida | Servidores de publicidad y de rastreo |
| Contenido para adultos | Apagada | Pornografía y otros sitios solo para adultos |
| Apuestas | Apagada | Casinos en línea, apuestas y póker |
| Redes sociales | Apagada | Facebook, Instagram, TikTok, Snapchat, X, Reddit, Discord y parecidas |
| Videojuegos | Apagada | Tiendas y servicios de juegos en línea como Steam, Roblox y Xbox |
| Streaming | Apagada | Video y música en línea como Netflix, YouTube y Spotify |

Cada categoría se puede cambiar para toda la casa, y un dispositivo puede tener un ajuste
distinto (por ejemplo, redes sociales apagadas solo en la tableta de un niño).

Límites, con honestidad:

- Las listas vienen de proyectos de voluntarios. Se les escapan algunos sitios y a veces
  bloquean uno que no deberían. Usa
  [Revisar un sitio web](#sitios-siempre-permitidos-y-revisar-un-sitio-web) para ver por
  qué está bloqueado un sitio y permitirlo.
- Videojuegos y streaming usan una lista corta incluida, solo con los servicios más
  grandes.
- Solo un bloqueo de "Malware y phishing" se describe como amenaza. Todo lo demás es una
  decisión de tu familia y se cuenta aparte.
- Las listas grandes se descargan de sus autores a tu propia computadora de Home Radar; una
  categoría recién encendida puede tardar unos minutos en llenarse la primera vez. Las
  listas y sus licencias están en el
  [README](../../README.es.md#listas-de-bloqueo-y-sus-licencias).

**Estado en el panel:** los interruptores de categorías están en el motor
(`/dns/categories`, `/devices/{id}/dns/categories`) pero no tienen pantalla en esta
versión. Si no cambias nada, se bloquean malware y phishing y anuncios y rastreadores, y lo
demás no.

## SafeSearch y el Modo restringido de YouTube

Los encuentras en **Configuración**, en la sección Protección.

- **Búsqueda segura en buscadores** oculta resultados explícitos y para adultos. Home Radar
  cubre exactamente tres: Google (google.com y 65 sitios por país, como google.com.mx y
  google.es), Bing y DuckDuckGo.
- **Modo restringido de YouTube** tiene tres niveles: apagado (los videos se reproducen
  como siempre), moderado (oculta la mayoría de los videos para adultos) y estricto (oculta
  más, incluidos algunos temas maduros; es el mejor para niños pequeños).

Los dos vienen apagados y se aplican a todos los dispositivos que usan Home Radar. Puedes
elegir algo distinto para un solo dispositivo en sus detalles. Funciona en cualquier
navegador y app sin instalar nada, porque Home Radar manda al dispositivo a la dirección
"segura" del propio buscador. Si esa dirección segura no responde, el buscador no carga, en
lugar de abrirse sin filtro.

Otros buscadores (Yahoo, Brave, Yandex y demás) no están cubiertos, y un dispositivo que
se salta las búsquedas de Home Radar también se salta esto. En YouTube quedan cubiertas las
direcciones que usan las apps de YouTube, además del sitio web.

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
  (La [ayuda siempre disponible](#ayuda-siempre-disponible) funciona de todos modos.)

Revisa o quita entradas en "Sitios siempre permitidos", en **Configuración**. Un cambio
puede tardar un momento en notarse en los dispositivos.

## El correo semanal

Un resumen corto de la semana enviado a un solo buzón: dispositivos nuevos, amenazas
bloqueadas y un consejo. Configúralo en **Configuración**, en "Correo semanal":

1. Escribe la dirección en "Enviar el resumen a" y guarda. Sin dirección, el correo queda
   apagado.
2. Home Radar envía por medio de tu propio proveedor de correo, así que necesita los datos
   del servidor de ese proveedor. Llena "Servidor de correo" en esa misma sección (las
   páginas de ayuda de tu proveedor dicen qué dirección, puerto y contraseña usar) y
   presiona **Enviar correo de prueba**. Mientras no agregues esos datos, el correo semanal
   está apagado.
3. En "Programación semanal" elige el día y la hora, o apaga el envío automático.
4. En "Resumen de seguridad" puedes ver lo que diría el correo de esta semana, o enviarlo
   ahora.

Sale cada semana, el domingo a las 6:00 PM hora de la casa, a menos que cambies la
programación. Si un envío falla, Home Radar lo vuelve a intentar no antes de una hora
después y nunca envía dos veces la misma semana. El mismo resumen aparece en la página de
Inicio.

## ¿Estoy protegido? y configuración del DNS

La página **¿Estoy protegido?** responde una sola pregunta: ¿cada
dispositivo de verdad está usando Home Radar? Muestra cuántos dispositivos están
protegidos, y **Probar mi protección** pide un sitio normal y uno que
debería bloquearse, y comprueba las dos respuestas. Tarda unos segundos.

**Configura la protección** te da una sola dirección para escribir
como servidor DNS, con un botón para copiarla:

- **La mejor forma: cambia tu router una vez.** Quedan cubiertos todos los dispositivos,
  incluso los que no puedes cambiar tú.
- **O ponlo en un solo dispositivo.** Hay pasos para Windows, Mac, iPhone/iPad, Android,
  Chromebook y consolas de videojuegos.
- **Imprimir las instrucciones** te da una hoja de una página para llevar junto al router.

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

La página **Salud del internet** te dice si el problema es tu internet o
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

La **revisión del router**, en la misma página, busca en tu router puertas
abiertas que un extraño en internet podría usar, como una página de inicio de sesión sin
cifrado o puertos abiertos para dispositivos. Puede tardar hasta un minuto.

## Controles de privacidad

La página **Privacidad** tiene dos partes.

**¿Quién te rastrea?** muestra las empresas de publicidad y analítica
con las que se comunican tus dispositivos y cuántas de esas solicitudes bloqueó Home Radar.

**Tus datos** cubre lo que guarda el propio Home Radar:

- **Conexiones externas**: cada servicio externo con el que habla Home Radar, qué envía,
  cómo apagarlo y qué no envía nunca.
- **Cuánto tiempo guardar el historial**: búsquedas de sitios (30 días de forma
  predeterminada), alertas (180 días) y revisiones de internet (14 días). Cambia el número
  de días o elige el valor recomendado. El historial más viejo se borra solo.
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

- **¿Mi hijo o hija puede llegar a una línea de crisis durante una pausa?** Sí, siempre.
  Mira [Ayuda siempre disponible](#ayuda-siempre-disponible).
- **Un sitio no abre.** Tráfico y luego "Revisar un sitio web".
- **Quiero el panel en español.** Usa el selector de idioma al final del menú lateral, o en
  Configuración. El modo oscuro está al lado.
- **Un dispositivo ignora las reglas.** Mira "¿Estoy protegido?" y luego los interruptores
  de "Evita que las apps se salten Home Radar". Un teléfono con datos móviles está fuera de
  tu red.
- **Bajó la calificación.** Abre la página de Alertas y cualquier dispositivo "Por
  revisar".
- **Todo está sin conexión.** Revisa primero la Salud del internet.
