// Spanish for what the appliance writes about daily life at home: alerts, the
// "What happened" timeline, the weekly summary, trust-score reasons, approvals,
// guest passes and bedtimes. Used through translateBackend() (src/lib/backendText.js),
// which also explains how {placeholders} are matched. Sentences whose Spanish depends
// on a count or a time of day live in backend-patterns.js.
export default {
  // ---- Alerts (backend/discovery/scan_runner.py, quarantine.py, dns/, monitor/)
  "New device connected": "Se conectó un dispositivo nuevo",
  "New device waiting for approval": "Un dispositivo nuevo espera tu aprobación",
  "Home Radar found 1 device on your network": "Home Radar encontró 1 dispositivo en tu red",
  "Home Radar found {count} devices on your network": "Home Radar encontró {count} dispositivos en tu red",
  "Review the list and approve the ones you recognize.": "Revisa la lista y aprueba los que reconozcas.",
  "From now on you'll get an alert when a new device joins.": "A partir de ahora recibirás una alerta cuando se conecte un dispositivo nuevo.",
  // As version 1 wrote it; the alert may still be in the list.
  "Review the list and approve the ones you recognize; you will only be alerted about new devices from now on.":
    "Revisa la lista y aprueba los que reconozcas. A partir de ahora recibirás una alerta cuando se conecte un dispositivo nuevo.",
  "{who} joined the network at {ip} ({mac}) and could not be identified yet.": "{who} se conectó a la red en {ip} ({mac}) y todavía no se pudo identificar.",
  "{who} joined the network at {ip} ({mac}) and looks like {a_type}.": "{who} se conectó a la red en {ip} ({mac}) y parece ser: {a_type}.",
  "{who} joined the network at {ip} ({mac}) and looks like {a_type} ({percent}% sure).": "{who} se conectó a la red en {ip} ({mac}) y parece ser: {a_type} ({percent}% de certeza).",
  "{who} joined the network ({mac}) and could not be identified yet.": "{who} se conectó a la red ({mac}) y todavía no se pudo identificar.",
  "{who} joined the network ({mac}) and looks like {a_type}.": "{who} se conectó a la red ({mac}) y parece ser: {a_type}.",
  "{who} joined the network ({mac}) and looks like {a_type} ({percent}% sure).": "{who} se conectó a la red ({mac}) y parece ser: {a_type} ({percent}% de certeza).",
  "It uses a private (randomized) Wi-Fi address, which phones and laptops do by default.":
    "Usa una dirección Wi-Fi privada (aleatoria), algo que los teléfonos y las laptops hacen por defecto.",
  "It may be {who} reconnecting with a new private address.": "Puede ser {who} que se volvió a conectar con otra dirección privada.",
  "It may be an existing device reconnecting with a new private address.": "Puede ser un dispositivo que ya conocías, que se volvió a conectar con otra dirección privada.",
  "{who} joined your network and is waiting for approval; it has no internet until you approve it.":
    "{who} se conectó a tu red y espera tu aprobación; no tiene internet hasta que lo apruebes.",
  "{who} joined your network and is waiting for approval; it has limited guest access until you approve it.":
    "{who} se conectó a tu red y espera tu aprobación; tiene acceso limitado de invitado hasta que lo apruebes.",
  "Suspicious connection: {address}": "Conexión sospechosa: {address}",
  "{who} contacted {address}; {source} confidence {percent}%.": "{who} se comunicó con {address}; certeza de {source}: {percent}%.",
  "Blocked a dangerous website: {domain}": "Se bloqueó un sitio web peligroso: {domain}",
  "{who} tried to reach {domain}, which is on a list of known malware, phishing or scam sites.":
    "{who} intentó entrar a {domain}, que está en una lista de sitios conocidos de malware, phishing o estafas.",
  "Home Radar blocked it, so nothing was loaded.": "Home Radar lo bloqueó, así que no se cargó nada.",
  "If this keeps happening, check that device for unwanted apps or browser extensions.":
    "Si sigue pasando, revisa si ese dispositivo tiene aplicaciones o extensiones del navegador que no quieres.",
  "Many Wi-Fi disconnect frames seen": "Se detectaron muchos intentos de desconexión del Wi-Fi",
  "Home Radar saw {count} Wi-Fi disconnect (deauthentication) frames aimed at many devices or broadcast to all of them in a short window ({total} in all).":
    "Home Radar vio {count} órdenes de desconexión de Wi-Fi (desautenticación) dirigidas a muchos dispositivos o a todos a la vez en poco tiempo ({total} en total).",
  "Home Radar saw {count} Wi-Fi disconnect (deauthentication) frames from one source in a short window ({total} in all).":
    "Home Radar vio {count} órdenes de desconexión de Wi-Fi (desautenticación) desde un mismo origen en poco tiempo ({total} en total).",
  "This can be ordinary roaming or a router restarting its Wi-Fi, but a sustained burst can also mean something is trying to knock devices off the network.":
    "Puede ser algo normal, como dispositivos que cambian de punto de acceso o un router que reinicia su Wi-Fi, pero una ráfaga sostenida también puede significar que algo intenta sacar dispositivos de la red.",
  "If devices keep dropping, restart the router and check that its Wi-Fi password and firmware are up to date.":
    "Si los dispositivos se siguen desconectando, reinicia el router y revisa que la contraseña del Wi-Fi y el firmware estén al día.",
  "This device may be using its own encrypted DNS": "Este dispositivo podría estar usando su propio DNS cifrado",
  "This device may be using its own encrypted DNS, which skips Home Radar's protection.":
    "Este dispositivo podría estar usando su propio DNS cifrado, que se salta la protección de Home Radar.",
  "To fix it, turn off 'Secure DNS', 'Private DNS' or 'DNS over HTTPS' in the browser or in the device's network settings, or turn on blocking of public encrypted DNS in Home Radar.":
    "Para arreglarlo, desactiva “DNS seguro”, “DNS privado” o “DNS sobre HTTPS” en el navegador o en los ajustes de red del dispositivo, o activa en Home Radar el bloqueo de los DNS cifrados públicos.",
  // This computer's own address (backend/monitor/address_guard.py)
  "Home Radar's address changed": "La dirección de Home Radar cambió",
  "Then turn Wi-Fi off and back on, on all your devices.": "Luego apaga y enciende el Wi-Fi en tus dispositivos.",
  "When that is done, open Protection in Home Radar and choose \"Yes, I moved it\".": "Cuando termines, abre Protección en Home Radar y elige «Sí, ya lo cambié».",
  "It is also using a different connection than before (cable or Wi-Fi).": "También usa una conexión distinta a la de antes (cable o Wi-Fi).",
  "Going back to that one fixes it too.": "Volver a la anterior también lo arregla.",
  "This is a different network than before.": "Esta es una red distinta a la de antes.",
  "If this computer is away from home right now, change nothing.": "Si esta computadora está fuera de casa en este momento, no cambies nada.",
  "If this computer is away from home or using a VPN, change nothing: bring it back home or turn the VPN off.": "Si esta computadora está fuera de casa o usa una VPN, no cambies nada: tráela de vuelta a casa o apaga la VPN.",
  "This computer was at {old} and is now at {new}.": "Esta computadora estaba en {old} y ahora está en {new}.",
  "Any router or device still set to {old} can't look up websites, so the internet may seem down at home.":
    "Ningún router o dispositivo que siga usando {old} puede consultar sitios web, así que en casa puede parecer que no hay internet.",
  "No other device has used Home Radar yet, so this only matters if your router or a device is set to {old}.":
    "Ningún otro dispositivo ha usado Home Radar todavía, así que esto solo importa si tu router o algún dispositivo usa {old}.",
  "If it is at home and you have a new router, set the DNS server in the router's settings to {new}.":
    "Si está en casa y tienes un router nuevo, pon {new} como servidor DNS en la configuración del router.",
  "To fix it, open your router's settings, find the DNS server {old} and change it to {new}.":
    "Para arreglarlo, abre la configuración de tu router, busca el servidor DNS {old} y cámbialo a {new}.",
  "Home Radar's address was confirmed as {address}": "Se confirmó que la dirección de Home Radar es {address}",

  "Unusual activity from {who}": "Actividad inusual de {who}",
  "Busier than usual online": "Más actividad en internet de lo habitual",
  "Contacting more websites than usual": "Visita más sitios web de lo habitual",
  "Sending more data than usual": "Envía más datos de lo habitual",
  "In the last hour this device recorded {amount} internet lookups, about {ratio} times its usual {usual}.":
    "En la última hora este dispositivo hizo {amount} consultas a internet, unas {ratio} veces lo habitual ({usual}).",
  "In the last hour this device recorded {amount} different websites, about {ratio} times its usual {usual}.":
    "En la última hora este dispositivo visitó {amount} sitios web distintos, unas {ratio} veces lo habitual ({usual}).",
  "In the last hour this device recorded {amount} bytes of traffic, about {ratio} times its usual {usual}.":
    "En la última hora este dispositivo movió {amount} bytes de tráfico, unas {ratio} veces lo habitual ({usual}).",
  "If you just switched it on or started using it, this is normal.": "Si acabas de encenderlo o de empezar a usarlo, es normal.",
  "Home Radar's habit model rated this hour {score} on a 0-1 unusualness scale (alerts start at {limit}).":
    "El modelo de hábitos de Home Radar puntuó esta hora con {score} en una escala de rareza de 0 a 1 (las alertas empiezan en {limit}).",
  "Nothing out of the ordinary in the hour checked.": "Nada fuera de lo normal en la hora revisada.",
  "(Simulated for demonstration.)": "(Simulado para la demostración.)",
  "(Simulated for demonstration -- no real threat-intel lookup was performed.)": "(Simulado para la demostración: no se consultó ninguna lista de amenazas real.)",

  // ---- After a restored backup (backend/alerts/smtp_settings.py)
  "Type your email password again": "Escribe otra vez la contraseña de tu correo",
  "Backups never contain your email password, so Home Radar lost it when a backup was restored.":
    "Las copias de seguridad nunca incluyen la contraseña de tu correo, así que se perdió al restaurar una.",
  "Type it again in Settings so it can send email.": "Escríbela otra vez en Configuración para que Home Radar pueda enviar correos.",
  "Your weekly email is paused until then.": "Tu correo semanal está en pausa hasta entonces.",

  // ---- Trust score reasons (backend/monitor/trust_scoring.py)
  "Every device starts at full health; points come off only for specific, fixable problems.":
    "Todos los dispositivos empiezan con la puntuación máxima; solo se restan puntos por problemas concretos que se pueden arreglar.",
  "Review this device and tap Trust if it is yours": "Revisa este dispositivo y toca Confiar si es tuyo",
  "Blocked from known malware sites 1 time": "Se le bloqueó la entrada a sitios de malware conocidos 1 vez",
  "Blocked from known malware sites {count} times": "Se le bloqueó la entrada a sitios de malware conocidos {count} veces",
  "In the last 24 hours this device tried to reach known malicious sites 1 time; Home Radar stopped it.":
    "En las últimas 24 horas este dispositivo intentó entrar a sitios maliciosos conocidos 1 vez; Home Radar lo detuvo.",
  "In the last 24 hours this device tried to reach known malicious sites {count} times; Home Radar stopped each attempt.":
    "En las últimas 24 horas este dispositivo intentó entrar a sitios maliciosos conocidos {count} veces; Home Radar detuvo cada intento.",
  "Check what is running on this device and scan it for malware.": "Revisa qué se está ejecutando en este dispositivo y pásale un antivirus.",
  "Contacted flagged sites 1 time": "Se comunicó con sitios señalados como peligrosos 1 vez",
  "Contacted flagged sites {count} times": "Se comunicó con sitios señalados como peligrosos {count} veces",
  "Threat intelligence flagged 1 lookup from this device in the last 24 hours.": "Las listas de amenazas señalaron 1 consulta de este dispositivo en las últimas 24 horas.",
  "Threat intelligence flagged {count} lookups from this device in the last 24 hours.": "Las listas de amenazas señalaron {count} consultas de este dispositivo en las últimas 24 horas.",
  "Check recent activity on this device and consider blocking it until it is clean.":
    "Revisa la actividad reciente de este dispositivo y considera bloquearlo hasta que esté limpio.",
  "Unusually broad network activity": "Actividad de red más amplia de lo normal",
  "This device contacted {count} different domains in 24 hours.": "Este dispositivo se comunicó con {count} dominios distintos en 24 horas.",
  "Check for unfamiliar apps or browser extensions.": "Busca aplicaciones o extensiones del navegador que no reconozcas.",
  "Open security alert": "Alerta de seguridad abierta",
  "Open security alerts ({count})": "Alertas de seguridad abiertas ({count})",
  "1 unresolved alert about this device.": "1 alerta sin resolver sobre este dispositivo.",
  "{count} unresolved alerts about this device.": "{count} alertas sin resolver sobre este dispositivo.",
  "Open the alerts, follow the advice, then mark them resolved.": "Abre las alertas, sigue los consejos y luego márcalas como resueltas.",
  "Out-of-character activity": "Actividad fuera de lo habitual",
  "This device is behaving differently from its usual daily pattern.": "Este dispositivo se está comportando distinto a su rutina diaria.",
  "Confirm the activity is expected, then resolve the alert.": "Confirma que esa actividad es la esperada y luego resuelve la alerta.",
  "Network exposure: {count} open issues": "Exposición en la red: {count} problemas abiertos",

  // ---- What happened (backend/timeline.py)
  "{who} joined your network": "{who} se conectó a tu red",
  "A new device showed up. Check that you recognize it.": "Apareció un dispositivo nuevo. Revisa que lo reconozcas.",
  "{who} was approved": "Se aprobó: {who}",
  "You said this device is allowed on your network.": "Indicaste que este dispositivo puede estar en tu red.",
  "{who} was blocked": "Se bloqueó: {who}",
  "Websites and most apps stop working on it while it uses Home Radar.": "Los sitios web y la mayoría de las apps dejan de funcionar en él mientras use Home Radar.",
  "{who} is waiting for approval": "{who} espera tu aprobación",
  "It has not been approved yet.": "Todavía no se ha aprobado.",
  "{who} no longer has to wait for approval": "{who} ya no tiene que esperar tu aprobación",
  "{who} got a guest pass for 1 hour": "{who} recibió un pase de invitado por 1 hora",
  "{who} got a guest pass for {count} hours": "{who} recibió un pase de invitado por {count} horas",
  "It can use the internet until the pass runs out.": "Puede usar internet hasta que se termine el pase.",
  "{who}'s guest pass was ended early": "Se terminó antes de tiempo el pase de invitado: {who}",
  "{who}'s guest pass ran out": "Se acabó el pase de invitado: {who}",
  "It is waiting for your approval again.": "Otra vez espera tu aprobación.",
  "A device is now called \"{label}\"": "Un dispositivo ahora se llama “{label}”",
  "{who} went back to its automatic name": "{who} volvió a su nombre automático",
  "New alert: {title}": "Alerta nueva: {title}",
  "An alert was marked as handled": "Una alerta se marcó como atendida",
  "\"{title}\" was resolved.": "Se resolvió “{title}”.",
  "An alert was resolved.": "Se resolvió una alerta.",
  "A protection setting changed": "Cambió un ajuste de protección",
  "A protection setting was changed.": "Se cambió un ajuste de protección.",
  "{who}'s safety score improved to {score}": "La puntuación de seguridad de {who} mejoró a {score}",
  "{who}'s safety score dropped to {score}": "La puntuación de seguridad de {who} bajó a {score}",
  "It improved from {before} to {after}.": "Mejoró de {before} a {after}.",
  "It dropped from {before} to {after}.": "Bajó de {before} a {after}.",
  "Stopped 1 lookup of a dangerous website": "Se detuvo 1 consulta de un sitio web peligroso",
  "Stopped {count} lookups of dangerous websites": "Se detuvieron {count} consultas de sitios web peligrosos",
  "Stopped 1 lookup of a dangerous website from {who}": "Se detuvo 1 consulta de {who} a un sitio web peligroso",
  "Stopped {count} lookups of dangerous websites from {who}": "Se detuvieron {count} consultas de {who} a sitios web peligrosos",
  "{who} tried to reach a known-bad website 1 time this hour.": "{who} intentó entrar a un sitio web peligroso conocido 1 vez en esta hora.",
  "{who} tried to reach a known-bad website {count} times this hour.": "{who} intentó entrar a un sitio web peligroso conocido {count} veces en esta hora.",
  "Example: {domain}.": "Ejemplo: {domain}.",
  "It was blocked before it could cause harm.": "Se bloqueó antes de que pudiera causar daño.",
  "Simulated: {title}": "Simulado: {title}",
  "Safe search was turned on for the kids' devices": "Se activó la búsqueda segura en los dispositivos de los niños",
  "{who}'s school-night bedtime started": "Empezó la hora de dormir entre semana de {who}",

  // ---- Things the family changed (events recorded by backend/api, quarantine.py, db/models.py)
  "Protection rules for this device were changed": "Se cambiaron las reglas de protección de este dispositivo",
  "Internet access was turned off for this device": "Se desactivó el acceso a internet de este dispositivo",
  "Internet access was turned back on for this device": "Se volvió a activar el acceso a internet de este dispositivo",
  "Security notifications were turned on": "Se activaron las notificaciones de seguridad",
  "Security notifications were turned off": "Se desactivaron las notificaciones de seguridad",
  "The internet lookup servers were changed": "Se cambiaron los servidores de consultas de internet",
  "Quarantine was turned off: new devices can use the internet right away": "Se desactivó la espera de aprobación: los dispositivos nuevos pueden usar internet de inmediato",
  "Quarantine was turned on: new devices wait for your approval before going online": "Se activó la espera de aprobación: los dispositivos nuevos esperan tu aprobación antes de conectarse a internet",
  "Quarantine was set to guest mode: new devices get limited access until you approve them": "Se activó el modo de invitados: los dispositivos nuevos tienen acceso limitado hasta que los apruebes",
  "{domain} is now always allowed for the whole household": "{domain} ahora está siempre permitido para todo el hogar",
  "{domain} is now always allowed on {who}": "{domain} ahora está siempre permitido en {who}",
  "{domain} is now allowed for a while for the whole household": "{domain} está permitido por un tiempo para todo el hogar",
  "{domain} is now allowed for a while on {who}": "{domain} está permitido por un tiempo en {who}",
  "{domain} was taken off the allowed list": "{domain} se quitó de la lista de permitidos",
  "Added {label} (kid)": "Se agregó a {label} (niño o niña)",
  "Added {label} (teen)": "Se agregó a {label} (adolescente)",
  "Added {label} (adult)": "Se agregó a {label} (adulto)",
  "Added {label} (guest)": "Se agregó a {label} (invitado)",
  "Removed {label}": "Se quitó a {label}",
  "Updated bedtimes for {label}": "Se cambió la hora de dormir de {label}",
  "Paused internet for {label} for 15 minutes": "Se pausó el internet de {label} por 15 minutos",
  "Paused internet for {label} for 1 hour": "Se pausó el internet de {label} por 1 hora",
  "Paused internet for {label} until tomorrow": "Se pausó el internet de {label} hasta mañana",
  "Paused internet for {label} until someone turns it back on": "Se pausó el internet de {label} hasta que alguien lo reactive",
  "Resumed internet for {label}": "Se reactivó el internet de {label}",
  // What to block (backend/api/category_routes.py)
  "{category} is now blocked for {who}": "{category}: bloqueo activado para {who}",
  "{category} is now allowed for {who}": "{category}: bloqueo desactivado para {who}",
  "{category} for {who} is back to the usual setting": "{category}: {who} vuelve al ajuste de siempre",
  "What to block was changed for {who}": "Cambió lo que se bloquea para {who}",
  "Paused the internet on {who} for 15 minutes": "Se pausó el internet en {who} por 15 minutos",
  "Paused the internet on {who} for 1 hour": "Se pausó el internet en {who} por 1 hora",
  "Paused the internet on {who} until tomorrow": "Se pausó el internet en {who} hasta mañana",
  "Paused the internet on {who} until someone turns it back on": "Se pausó el internet en {who} hasta que alguien lo reactive",
  "Paused the internet on {who} for a while": "Se pausó el internet en {who} por un tiempo",
  "Turned the internet back on for {who}": "Se reactivó el internet en {who}",
  "Weekly digest emailed": "Se envió por correo el resumen semanal",
  "Weekly digest could not be sent: {message}": "No se pudo enviar el resumen semanal: {message}",

  // ---- Weekly summary (backend/timeline.py)
  "A quiet week: nothing needed your attention.": "Una semana tranquila: nada necesitó tu atención.",
  "Home Radar stopped 1 lookup of a dangerous website.": "Home Radar detuvo 1 consulta de un sitio web peligroso.",
  "Home Radar stopped {count} lookups of dangerous websites.": "Home Radar detuvo {count} consultas de sitios web peligrosos.",
  "Most came from {who}.": "La mayoría vino de {who}.",
  "1 new device joined your network.": "Se conectó 1 dispositivo nuevo a tu red.",
  "{count} new devices joined your network.": "Se conectaron {count} dispositivos nuevos a tu red.",
  "1 new device joined your network: {who}.": "Se conectó 1 dispositivo nuevo a tu red: {who}.",
  "{count} new devices joined your network: {list}.": "Se conectaron {count} dispositivos nuevos a tu red: {list}.",
  "{count} new devices joined your network: {list}, and {more} more.": "Se conectaron {count} dispositivos nuevos a tu red: {list} y {more} más.",
  "You blocked 1 device.": "Bloqueaste 1 dispositivo.",
  "You blocked {count} devices.": "Bloqueaste {count} dispositivos.",
  "1 alert raised, 1 still open.": "1 alerta, que sigue abierta.",
  "{count} alerts raised, 1 still open.": "{count} alertas, 1 sigue abierta.",
  "{count} alerts raised, {open} still open.": "{count} alertas, {open} siguen abiertas.",
  "1 alert raised, all handled.": "1 alerta, ya atendida.",
  "{count} alerts raised, all handled.": "{count} alertas, todas atendidas.",
  "Protection settings were changed 1 time.": "Los ajustes de protección se cambiaron 1 vez.",
  "Protection settings were changed {count} times.": "Los ajustes de protección se cambiaron {count} veces.",
  "Internet was paused 1 time.": "El internet se pausó 1 vez.",
  "Internet was paused {count} times.": "El internet se pausó {count} veces.",
  "1 change in device safety scores worth a look.": "Hubo 1 cambio en las puntuaciones de seguridad de los dispositivos que conviene mirar.",
  "{count} changes in device safety scores worth a look.": "Hubo {count} cambios en las puntuaciones de seguridad de los dispositivos que conviene mirar.",
  "1 ad or tracking request was blocked.": "Se bloqueó 1 solicitud de anuncios o rastreo.",
  "{count} ad and tracking requests were blocked.": "Se bloquearon {count} solicitudes de anuncios y rastreo.",

  // ---- Bedtimes (backend/insights/bedtime.py)
  "Bedtime isn't working: the times aren't valid": "La hora de dormir no funciona: las horas no son válidas",
  "Bedtime isn't working: the start and end times are the same": "La hora de dormir no funciona: empieza y termina a la misma hora",
};
