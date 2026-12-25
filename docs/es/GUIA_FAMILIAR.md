# Guía familiar de Home Radar

Una guía en lenguaje sencillo para mamás y papás. No necesitas saber de redes.
Read in English: [Family guide](../FAMILY_GUIDE.md).

Todo lo que lees aquí describe lo que Home Radar 2.0 hace hoy, con los nombres que ves en la
pantalla. También decimos lo que no puede hacer, en "Límites, con honestidad".

## La idea que debes entender primero

Home Radar protege un dispositivo cuando ese dispositivo le pide a Home Radar que busque
los sitios web (ese servicio de búsqueda se llama DNS). Los bloqueos, la hora de dormir,
las pausas y la búsqueda segura funcionan respondiendo, o negándose a responder, esas
búsquedas. De ahí salen tres cosas:

- Un dispositivo que no usa Home Radar para sus búsquedas no queda filtrado. Mira
  [¿Estoy protegido?](#estoy-protegido-y-configuración-del-dns).
- Un dispositivo que sí lo usa depende de él. Si la computadora de Home Radar está apagada,
  los sitios web dejan de abrirse en ese dispositivo. Mira qué hacer en
  [Respuestas rápidas](#respuestas-rápidas).
- Home Radar ve los *nombres* de los sitios (por ejemplo `youtube.com`), no las páginas,
  los mensajes ni los videos.

## La calificación de seguridad

**Cada dispositivo tiene una puntuación de confianza de 0 a 100, que muestra qué tan sano
está.** Todos empiezan en 100, y solo se restan puntos por un problema concreto que puedes atender:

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

De 97 en adelante es A+, 90 es A, 80 es B, 70 es C, 60 es D y menos que eso es F. Hasta que
revises tu primer dispositivo, y mientras no haya nada mal, Inicio dice que todavía no hay
calificación en lugar de ponerte una letra.

Algunas cosas que son a propósito:

- Los anuncios y rastreadores nunca bajan la calificación, por muchos que se bloqueen.
- Un dispositivo que bloqueaste nunca te cuesta puntos. Bloquear a un intruso solo ayuda.
- "Se conectó un dispositivo nuevo" es una invitación a revisarlo, no una amenaza.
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

![El panel de una tableta simulada: puntuación 91 y, en "Por qué esta puntuación de confianza", el motivo: se bloqueó 3 veces al intentar entrar en sitios de malware conocidos, lo que resta 9 puntos, con lo que conviene hacer.](../images/device-es-dark.webp)

## Revisar dispositivos nuevos

Los dispositivos nuevos aparecen en la página **Dispositivos** marcados como "Por revisar".
Abre uno y usa "Decide sobre este dispositivo":

- **Confiar en este dispositivo** si es tuyo.
- **Bloquear este dispositivo** para que los sitios web y la mayoría de las apps dejen de
  funcionar en él (si usa Home Radar). Sigue conectado a tu Wi-Fi. Para sacar por completo
  el dispositivo de un desconocido, cambia la contraseña del Wi-Fi.
- **Restablecer decisión** lo regresa a tu lista de revisión.

¿No sabes qué es? Mira el fabricante, el tipo de dispositivo y los "Sitios web recientes"
en ese mismo panel. Un teléfono que usa una dirección de hardware privada (aleatoria) puede
volver a aparecer como dispositivo nuevo.

## Aprobar antes de dar acceso y pases de invitado

Home Radar puede detener los dispositivos nuevos hasta que tú los apruebes. El ajuste de la
casa tiene tres opciones:

| Tu elección en Configuración | Qué recibe un dispositivo nuevo |
|---|---|
| Dejar que los dispositivos nuevos se conecten de inmediato (al empezar) | Acceso normal. Lo revisas cuando quieras. |
| Retener los dispositivos nuevos hasta que yo los apruebe | Ninguna búsqueda de sitios hasta que lo apruebes. |
| Dejar que se conecten y pedirme que los revise | Acceso hasta que lo revises. En esta versión solo se aplican las reglas del propio dispositivo (pausa, sitios bloqueados, hora de dormir); está previsto un filtro de invitado más estricto. |

Lo que debes saber:

- Retenerlos viene **apagado**, porque un dispositivo que de pronto se queda sin internet puede dejar
  a la familia sin sus equipos de casa inteligente o de trabajo.
- Al encenderlo solo afecta a los dispositivos que se ven por primera vez **después** de
  encenderlo. Los que ya estaban en tu red, la computadora de Home Radar y tu router nunca
  quedan detenidos. Un punto de acceso adicional o un equipo mesh cuenta como dispositivo
  nuevo: apruébalo una vez.
- Marcar un dispositivo como de confianza lo libera. Volver a "Dejar que los
  dispositivos nuevos se conecten de inmediato" libera a todos de una vez.
- Un **pase de invitado** deja conectarse a un dispositivo en espera por 1 hora, 4 horas
  o 1 día. Cuando se acaba, el dispositivo vuelve a esperar. Puedes
  terminar el pase antes.
- Recibes una alerta de dispositivo nuevo en espera de aprobación.
- Home Radar reconoce a un dispositivo por su dirección de red (MAC), que se puede copiar.
  La aprobación detiene a los invitados comunes, no a una persona decidida. Si tienes
  dudas, cambia la contraseña del Wi-Fi.

**Dónde está:** en **Configuración**, sección Protección, en "Aprobación de dispositivos
nuevos". Ahí mismo se listan los dispositivos en espera, con botones para **aprobar**,
**bloquear** y dar un pase de invitado. La alerta de dispositivo nuevo en espera también trae
sus propios botones de aprobar y bloquear.

## Perfiles de la familia

Un perfil agrupa los dispositivos de una persona para que una regla se aplique a todos.
Cada persona tiene un nombre (hasta 40 caracteres), un emoji y un color opcionales, y un
rol: niño o niña, adolescente, adulto o invitado. Un
dispositivo pertenece a una sola persona a la vez; si lo asignas a otra, se mueve.

El perfil también te da un resumen de "hoy" de esa persona, con un tiempo activo estimado.
Es una estimación: Home Radar cuenta los tramos de 5 minutos del día en que alguno de sus
dispositivos buscó un sitio web, así que la actividad de fondo puede contar de más y una
lectura larga puede contar de menos.

Si quitas un dispositivo de una persona, se le quitan la hora de dormir, la pausa y las
elecciones de qué bloquear que venían de esa persona.

**Dónde está:** en la página **Familia** (en **Más** si usas el teléfono). Agrega a una
persona, elige sus dispositivos y usa los controles de pausa y hora de dormir que se
explican en la siguiente sección. **Qué bloquear**, en la tarjeta de la persona, se explica
[más abajo](#bloquear-tipos-de-sitios-web).

## Pausar el internet y la hora de dormir

**En el panel (un dispositivo a la vez)** - abre un dispositivo y ve a "Reglas y hora de
dormir":

- **Acceso a internet**: apágalo para pausar las búsquedas de ese dispositivo hasta que lo
  vuelvas a encender.
- **Hora de dormir**: pon "Inicio de la hora de dormir" y "Fin de la hora de dormir" para
  pausar el dispositivo cada noche de forma automática, por ejemplo de 9:00 PM a 7:00 AM.
  El horario puede cruzar la medianoche. Los sitios de tu lista de
  [siempre permitidos](#sitios-siempre-permitidos-y-revisar-un-sitio-web) se siguen
  abriendo a la hora de dormir.
- **Sitios web bloqueados**: una lista separada por comas, solo para ese dispositivo.

La página de Inicio reúne tus horas de dormir en un solo lugar: abre "Esta semana y en total".

**En la página Familia (una persona, todos sus dispositivos)**

- **Pausas con tiempo**: 15 minutos, 1 hora, "Hasta mañana" o "Hasta que yo lo reanude".
  "Hasta mañana" termina a la hora de despertar de la casa (7:00 AM mientras no la cambies
  en "Reloj del hogar", en Configuración); una pausa que empieza a las 2 AM termina a las
  7 AM de esa misma mañana. Las pausas con tiempo terminan solas.
- **Hora de dormir en noches de escuela y de fin de semana**: cada persona puede tener dos
  horarios. Las noches de escuela son las de domingo a jueves; las de fin de semana son
  viernes y sábado. Una noche lleva el nombre del día en que empieza, así que las 2 AM del
  sábado todavía son parte de la noche del viernes, y una hora de dormir de fin de semana a
  las 12:30 AM vale para la noche del viernes y la del sábado. Cada horario necesita inicio
  y fin.
- Pausar a una persona, o cambiar sus horas de dormir, se copia a todos sus dispositivos y
  queda anotado en el registro de actividad de la casa.
- Las horas de dormir y las pausas siguen el reloj del hogar. Pon tu zona horaria en "Reloj
  del hogar", en Configuración, sobre todo si Home Radar corre en Docker, que de otro modo
  usa la hora UTC.

**¿Pausa u hora de dormir?** A la hora de dormir, los sitios siempre permitidos se siguen
abriendo, lo que sirve para un sitio de tareas o de música. Durante una pausa no se abre
nada nuevo, esté permitido o no, salvo la [ayuda siempre disponible](#ayuda-siempre-disponible).

**Límites, con honestidad.** Una pausa o una hora de dormir detiene las búsquedas nuevas de sitios. Una app que
ya está conectada, o un video que ya se está reproduciendo, puede seguir un rato. Un
teléfono que cambia a datos móviles ya no está en tu red.

**Teléfonos con plan de datos.** De vez en cuando, un teléfono prueba si tu Wi-Fi funciona, y
puede usar los datos móviles si cree que el Wi-Fi falla. Por eso una pausa o la hora de dormir
no toca dos nombres: el que usan los iPhone para esa prueba (`captive.apple.com`) y el primero
de los dos que usa Android (`connectivitycheck.gstatic.com`). No abren nada más. La segunda
prueba de Android va al sitio de Google, que la pausa sí cierra, así que un teléfono Android
puede cambiar de todos modos. Si el teléfono de tu hijo o hija tiene plan de datos, pon límites
también en el teléfono: Tiempo en pantalla en un iPhone, Family Link en un Android.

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

**Nunca se anota.** Estas visitas no aparecen en Consultas de sitios web, en las alertas, en "Qué pasó", en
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

![El panel Qué bloquear, con un interruptor para cada tipo de sitio. Malware y phishing está siempre activada, los anuncios y rastreadores se bloquean y lo demás se permite. Datos simulados.](../images/what-to-block-es-light.webp)

**Dónde está:**

- **Para todos en casa:** en la página **Protección**, en **Qué bloquear**. Cada tipo tiene un
  interruptor que dice "Bloqueado" o "Permitido", para quién es distinto y cuántas
  búsquedas de sitios se bloquearon en las últimas 24 horas (abrir un solo sitio puede
  causar varias). Los cambios se guardan de inmediato. Si falta descargar
  alguna lista, el panel lo avisa arriba y te ofrece el botón **Actualizar listas**.
- **Para una persona:** en la página **Familia**, **Qué bloquear** en su tarjeta. Cada tipo
  puede quedar "Igual que en casa", "Bloquear" o "Permitir". Se aplica a todos sus
  dispositivos, también a los que agregues después.
- **Para un dispositivo:** abre el dispositivo y ve a **Qué bloquear**, en "Reglas y hora de
  dormir".

Puedes empezar por la edad y cambiar después lo que quieras:

| Punto de partida | Bloquea | Todo lo demás |
|---|---|---|
| Niño o niña | Anuncios y rastreadores, contenido para adultos, apuestas, redes sociales | Igual que en casa |
| Adolescente | Contenido para adultos, apuestas | Igual que en casa |
| Adulto | Nada más | Igual que en casa |

**¿Qué elección cuenta?** La más cercana: la del dispositivo, luego la de la persona y luego
la de la casa. Entre una persona y su dispositivo, manda la más reciente. Si permites las
redes sociales en la tableta de Mia después de bloquearlas para Mia, la tableta las conserva
hasta que cambies otra vez las redes sociales para Mia. Su tarjeta avisa cuando un
dispositivo es distinto, y ahí mismo, en **Qué bloquear**, se ve en qué. Cuando un
dispositivo deja de ser de una persona, o quitas a la persona, vuelve a lo que tenía antes.

Límites, con honestidad:

- Las listas vienen de proyectos de voluntarios. Se les escapan algunos sitios y a veces
  bloquean uno que no deberían. Usa
  [Revisar un sitio web](#sitios-siempre-permitidos-y-revisar-un-sitio-web) para ver por
  qué está bloqueado un sitio y permitirlo.
- Videojuegos y streaming usan una lista corta incluida, solo con los servicios más
  grandes; es posible que otros menos conocidos sí abran.
- Solo un bloqueo de "Malware y phishing" se describe como amenaza. Todo lo demás es una
  decisión de tu familia y se cuenta aparte.
- Las listas grandes se descargan de sus autores a tu propia computadora de Home Radar; cuando
  empiezas a bloquear una categoría, para la casa, una persona o un dispositivo, su lista
  comienza a descargarse en segundos. Hasta que llegue, lo que puede tardar unos minutos,
  solo se bloquean los sitios más conocidos de ese tipo, y la página te lo avisa. Las listas
  y sus licencias están en el
  [README](../../README.es.md#listas-de-bloqueo-y-sus-licencias).
- Bloquear redes sociales, videojuegos o streaming también puede afectar a apps que usan los
  mismos servidores. Si algo que necesitas deja de funcionar, elige "Permitir" para esa
  persona o ese dispositivo.
- Las elecciones se guardan aunque la protección esté apagada, pero no se bloquea nada hasta
  que esté encendida.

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

Cuando un sitio no abre, ve a **Protección** y usa **Revisar un sitio web**. Escribe la
dirección y Home Radar te dice qué haría y por qué: qué regla coincidió, si está en tu
lista de siempre permitidos, o que nada en Home Radar lo detiene (en ese caso el problema
probablemente es el sitio o tu conexión). **Mostrar cómo se decidió** muestra cada pregunta que
se hizo Home Radar, también para [otra hora del día](guide/engine-frame.md).

Si está bloqueado, **Permitir este sitio web** lo agrega a tu lista de siempre permitidos:

- Para toda la casa o para un solo dispositivo.
- Para siempre o por un tiempo fijo (de 1 minuto a 1 año).
- Si el sitio está en una lista de sitios conocidos de malware, phishing o estafas, Home
  Radar te avisa y te pide confirmar que entiendes el riesgo. Elige "Mantener bloqueado" a
  menos que estés seguro.
- Un sitio permitido se abre incluso a la hora de dormir, y aunque esté en la lista de
  "Sitios web bloqueados" de ese dispositivo. Quítalo de aquí si quieres que la hora de
  dormir también lo detenga.
- Si más adelante un sitio permitido aparece en la lista de sitios peligrosos, se bloquea
  de nuevo hasta que confirmes la advertencia. La lista lo muestra como "Sigue bloqueado".
- Algunos bloqueos no se pueden anular con una regla de permitir. Permitir un sitio tampoco
  ayuda a un dispositivo que bloqueaste o que tiene el internet en pausa; quita eso primero.
  (La [ayuda siempre disponible](#ayuda-siempre-disponible) funciona de todos modos.)

Revisa o quita entradas en "Sitios siempre permitidos", en la página **Protección**. Un cambio
puede tardar un momento en notarse en los dispositivos.

## El correo semanal

Un resumen corto de la semana enviado a un solo buzón: tu puntuación, los
dispositivos nuevos, las alertas de la semana y lo que se bloqueó.
Configúralo en **Configuración**, en "Mensajes", "Correo semanal":

1. Escribe la dirección en "Enviar el resumen a", elige el idioma del correo (inglés o
   español) y guarda. Sin dirección, el correo queda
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
Inicio: abre "Esta semana y en total".

## ¿Estoy protegido? y configuración del DNS

Abre **Protección** en el menú (en **Más** si usas el teléfono). La página se titula "¿Estoy
protegido?" y responde una sola pregunta: ¿cada dispositivo de verdad está usando Home
Radar? Muestra cuántos dispositivos están protegidos, y **Probar mi protección** pide un
sitio normal y uno que debería bloquearse, y comprueba las dos respuestas. Tarda unos
segundos.

**Configura la protección** te da una sola dirección para escribir
como servidor DNS, con un botón para copiarla:

- **La mejor opción: cambia tu router una sola vez.** Quedan cubiertos casi todos los
  dispositivos, incluso los que no puedes cambiar tú. Un dispositivo con su propio ajuste
  de DNS o una VPN todavía puede saltarse Home Radar. Antes de cambiarlo, anota el ajuste
  de DNS que tiene tu router ahora.
- **O configúralo en un solo dispositivo.** Hay pasos para Windows, Mac, iPhone/iPad, Android,
  Chromebook y consolas de videojuegos.
- **Imprimir las instrucciones** te da una hoja de una página para llevar junto al router.

**Imprime primero la tarjeta de rescate.** Cuando tu router ya usa Home Radar, los sitios
web dejan de abrirse en casa si esta computadora está apagada. La tarjeta de rescate es una
página para el refrigerador, en español o en inglés: cómo saber si la causa es Home Radar,
cómo dejar el router como estaba, y espacio para anotar el DNS anterior y el nombre y el
teléfono de alguien que pueda ayudar.

**Conserva esta dirección.** El router envía a todos a la dirección de esta computadora, así
que esa dirección no debe cambiar. La guía te muestra cómo reservarla en tu router y te da
una marca verde cuando ya es estable. Si cambia de todos modos, recibes una sola alerta con
la dirección anterior, la nueva y los pasos para arreglarlo.
[Más sobre esto](SOLUCION_DE_PROBLEMAS.md#la-dirección-de-home-radar-cambió).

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
teléfonos pueden mandar sus búsquedas por una ruta privada que Home Radar no ve. Dos
interruptores cierran los huecos más comunes y un tercero te avisa quién lo intenta:

- *Evita que las apps desactiven el DNS*: les dice a los navegadores y a los dispositivos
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
- **Consultas de sitios web**: ¿se están encontrando los nombres de los sitios? Si no, las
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

La pestaña **Privacidad** de la página **Protección** tiene dos partes.

**¿Quién te rastrea?** muestra las empresas de publicidad y analítica
con las que se comunican tus dispositivos y cuántas de esas solicitudes bloqueó Home Radar.

**Tus datos** cubre lo que guarda el propio Home Radar:

- **Conexiones externas**: cada servicio externo con el que habla Home Radar, qué envía,
  cómo apagarlo y qué no envía nunca.
- **Cuánto tiempo guardar el historial**: búsquedas de sitios (30 días de forma
  predeterminada), alertas (180 días) y revisiones de internet (14 días). Cambia el número
  de días o elige el valor recomendado. El historial más viejo se borra más o
  menos cada hora. Las alertas abiertas se quedan hasta que alguien las atiende o caducan
  (las notas a los 30 días, los avisos a los 90).
- **Descargar mis datos**: una copia de lo guardado (dispositivos, familia y reglas,
  alertas, búsquedas de sitios y configuración, hasta las 200,000 entradas más recientes
  de cada tipo) en JSON o como hojas de cálculo en un ZIP. Nunca se incluyen
  contraseñas ni claves.
- **Eliminar historial**: elige qué borrar (búsquedas de sitios, alertas, la actividad de
  "Qué pasó", revisiones de internet), revisa y confirma. La confirmación caduca, y una
  caducada no borra nada. Deja marcada la casilla de las copias de seguridad anteriores
  para que el historial desaparezca también de ellas. Si no, lo conservan hasta que otras
  más nuevas las reemplazan (Home Radar guarda las siete más recientes, más o menos una
  semana). Las copias que guardaste en otro lugar tienes que borrarlas tú. Tus
  dispositivos y tu configuración no se tocan.

Una nota para las familias: el historial de búsquedas muestra qué sitios visitó cada
dispositivo. Vale la pena hablarlo abiertamente con los hijos mayores, y acortar el
historial es una decisión razonable.

## Respuestas rápidas

- **¿Mi hijo o hija puede llegar a una línea de crisis durante una pausa?** Sí, siempre.
  Mira [Ayuda siempre disponible](#ayuda-siempre-disponible).
- **Un sitio no abre.** Protección y luego "Revisar un sitio web".
- **Quiero el panel en español.** Usa el selector de idioma al final del menú lateral, o en
  Configuración. El modo oscuro está al lado.
- **Un dispositivo ignora las reglas.** Abre **Protección** en el menú y luego revisa los
  interruptores de "Evita que las apps se salten Home Radar" en Configuración. Un teléfono con datos móviles está fuera de
  tu red.
- **Bajó la calificación.** Abre la página de Alertas y cualquier dispositivo "Por
  revisar".
- **No abre ningún sitio en toda la casa.** Primero revisa que la computadora de Home Radar
  esté encendida: los dispositivos que la usan para buscar sitios no pueden abrirlos sin
  ella. Si no logras encenderla, pon de nuevo el ajuste de DNS anterior en el router y
  apaga y enciende el Wi-Fi. Si Home Radar está funcionando, mira la Salud del internet.
