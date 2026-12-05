// Spanish for text the BACKEND writes in English: alert titles and descriptions,
// timeline items, protection headlines and internet-health summaries.
//
// The default export holds the fixed sentences (it is merged into the normal
// dictionary, so t() knows them too). `patterns` holds sentences that carry a
// name or a number: [regex, (match, tr) => Spanish], where tr() translates a
// captured piece again (a nested alert title, "A device", a duration).
// Used through translateBackend() in src/lib/backendText.js.
const n = (count, one, many) => `${count} ${Number(count) === 1 ? one : many}`;

export default {
  // Alerts
  "New device connected": "Nuevo dispositivo conectado",
  "New device waiting for approval": "Nuevo dispositivo esperando aprobación",
  "Wi-Fi Deauthentication Attack Detected": "Se detectó un ataque de desautenticación Wi-Fi",
  "This device may be using its own encrypted DNS": "Este dispositivo podría estar usando su propio DNS cifrado",
  "This device may be using its own encrypted DNS, which skips Home Radar's protection. To fix it, turn off 'Secure DNS', 'Private DNS' or 'DNS over HTTPS' in the browser or in the device's network settings, or turn on blocking of public encrypted DNS in Home Radar.":
    "Este dispositivo podría estar usando su propio DNS cifrado, lo que se salta la protección de Home Radar. Para arreglarlo, desactiva «DNS seguro», «DNS privado» o «DNS sobre HTTPS» en el navegador o en los ajustes de red del dispositivo, o activa el bloqueo de DNS cifrados públicos en Home Radar.",
  "Review the list and approve the ones you recognize; you will only be alerted about new devices from now on.":
    "Revisa la lista y aprueba los que reconozcas; a partir de ahora solo recibirás avisos de dispositivos nuevos.",
  "It uses a private (randomized) Wi-Fi address, which phones and laptops do by default.":
    "Usa una dirección Wi-Fi privada (aleatoria), algo que los teléfonos y portátiles hacen por defecto.",
  "This may be a Flipper Zero or similar tool attempting to disconnect devices.":
    "Puede ser un Flipper Zero o una herramienta parecida intentando desconectar dispositivos.",
  "Home Radar blocked it, so nothing was loaded.": "Home Radar lo bloqueó, así que no se cargó nada.",
  "If this keeps happening, check that device for unwanted apps or browser extensions.":
    "Si sigue pasando, revisa ese dispositivo en busca de aplicaciones o extensiones del navegador no deseadas.",
  "A device": "Un dispositivo",

  // Timeline
  "A new device showed up. Check that you recognise it.": "Apareció un dispositivo nuevo. Comprueba que lo reconoces.",
  "You said this device is allowed on your network.": "Dijiste que este dispositivo puede estar en tu red.",
  "This device can no longer use your internet connection.": "Este dispositivo ya no puede usar tu conexión a internet.",
  "It has not been approved yet.": "Todavía no ha sido aprobado.",
  "An alert was marked as handled": "Una alerta se marcó como atendida",
  "An alert was resolved.": "Se resolvió una alerta.",
  "A protection setting changed": "Cambió un ajuste de protección",
  "A protection setting was changed.": "Se cambió un ajuste de protección.",
  "It was blocked before it could cause harm.": "Se bloqueó antes de que pudiera causar daño.",
  "A quiet week: nothing needed your attention.": "Una semana tranquila: nada necesitó tu atención.",

  // Protection
  "Web filtering is turned off, so none of your devices are being protected by Home Radar.":
    "El filtrado web está apagado, así que Home Radar no está protegiendo ninguno de tus dispositivos.",
  "Web filtering is switched on but isn't running right now, so your devices are not protected.":
    "El filtrado web está activado pero no está funcionando ahora mismo, así que tus dispositivos no están protegidos.",
  "No devices have been found on your network yet, so nothing is protected yet.":
    "Todavía no se han encontrado dispositivos en tu red, así que aún no hay nada protegido.",
  "The rest still need to be pointed at Home Radar.": "El resto todavía tiene que apuntar a Home Radar.",
  "Filtering works: normal sites load and known bad sites are blocked.":
    "El filtrado funciona: los sitios normales cargan y los sitios peligrosos conocidos se bloquean.",
  "Home Radar's filter isn't answering as expected. Make sure it is running and listening.":
    "El filtro de Home Radar no responde como se esperaba. Asegúrate de que esté funcionando y escuchando.",
  "Blocking looks fine, but normal websites didn't load through the filter.":
    "El bloqueo parece estar bien, pero los sitios normales no cargaron a través del filtro.",
  "Normal websites load, but the blocking check didn't pass.":
    "Los sitios normales cargan, pero la prueba de bloqueo no pasó.",
  "Protection is turned off, so Home Radar isn't blocking anything.":
    "La protección está apagada, así que Home Radar no está bloqueando nada.",
  "Home Radar isn't protecting your devices yet.": "Home Radar todavía no protege tus dispositivos.",

  // Internet health
  "No internet checks have run yet.": "Todavía no se ha hecho ninguna comprobación de internet.",
  "Your internet is working normally.": "Tu internet funciona con normalidad.",
  "Your internet is down.": "Tu internet no funciona.",
  "Your internet is down. Your router can't be reached, so check its power and Wi-Fi.":
    "Tu internet no funciona. No se puede llegar a tu router, así que revisa su corriente y el Wi-Fi.",
  "Your internet is down. Your router is fine, so your internet provider may have a problem.":
    "Tu internet no funciona. Tu router está bien, así que tu proveedor de internet puede tener un problema.",
  "Websites are failing to look up addresses. Try switching your upstream DNS server.":
    "Los sitios web no logran resolver direcciones. Prueba a cambiar tu servidor DNS.",
  "Your internet is slower than usual.": "Tu internet va más lento de lo normal.",
  "Your internet had a brief hiccup. We're keeping an eye on it.":
    "Tu internet tuvo un fallo breve. Lo estamos vigilando.",
  "The router could not be reached, so the problem is likely the router, Wi-Fi or power.":
    "No se pudo llegar al router, así que el problema probablemente sea el router, el Wi-Fi o la corriente.",
  "The router was reachable, so the problem was likely your internet provider.":
    "Se podía llegar al router, así que el problema probablemente fue tu proveedor de internet.",
  "Websites loaded but name lookups failed, so the DNS server you use was the problem. Switching to a different upstream DNS server in Settings may help.":
    "Los sitios cargaban pero fallaba la resolución de nombres, así que el problema era el servidor DNS que usas. Cambiar a otro servidor DNS en Ajustes puede ayudar.",
  "Your connection was responding much more slowly than usual.":
    "Tu conexión respondía mucho más lento de lo normal.",
  "No router checkup has been run yet.": "Todavía no se ha hecho ninguna revisión del router.",
  "less than a minute": "menos de un minuto",
};

export const patterns = [
  // Alerts
  [/^Home Radar found (\d+) devices? on your network\.?$/, (m) => `Home Radar encontró ${n(m[1], "dispositivo", "dispositivos")} en tu red${m[0].endsWith(".") ? "." : ""}`],
  [/^Suspicious connection: (.+)$/, (m) => `Conexión sospechosa: ${m[1]}`],
  [/^Blocked a dangerous website: (.+)$/, (m) => `Se bloqueó un sitio web peligroso: ${m[1]}`],
  [/^Unusual activity from (.+)$/, (m, tr) => `Actividad inusual de ${tr(m[1])}`],
  [/^(.+) joined your network and is waiting for approval; it has (limited guest access|no internet) until you approve it\.$/,
    (m, tr) => `${tr(m[1])} se conectó a tu red y está esperando aprobación; ${m[2] === "no internet" ? "no tiene internet" : "tiene acceso limitado de invitado"} hasta que lo apruebes.`],
  [/^(.+) joined the network at (\S+) \((\S+)\) and could not be identified yet\.$/,
    (m, tr) => `${tr(m[1])} se conectó a la red en ${m[2]} (${m[3]}) y todavía no se pudo identificar.`],
  [/^(.+) joined the network at (\S+) \((\S+)\) and looks like a (.+?)(?: \((\d+)% sure\))?\.$/,
    (m, tr) => `${tr(m[1])} se conectó a la red en ${m[2]} (${m[3]}) y parece ser: ${m[4]}${m[5] ? ` (${m[5]}% de certeza)` : ""}.`],
  [/^It may be (.+) reconnecting with a new private address\.$/, (m) => `Puede ser ${m[1]} volviendo a conectarse con una nueva dirección privada.`],
  [/^(\S+) contacted (\S+); (.+) confidence (\d+)%\.$/, (m) => `${m[1]} contactó con ${m[2]}; confianza de ${m[3]}: ${m[4]}%.`],
  [/^Detected (\d+) deauth frames from MAC (\S+)\.$/, (m) => `Se detectaron ${m[1]} tramas de desautenticación desde la MAC ${m[2]}.`],
  [/^(.+) tried to reach (\S+), which is on a list of known malware, phishing or scam sites\.$/,
    (m, tr) => `${tr(m[1])} intentó entrar en ${m[2]}, que está en una lista de sitios conocidos de malware, phishing o estafas.`],

  // Timeline
  [/^New alert: (.+)$/, (m, tr) => `Nueva alerta: ${tr(m[1])}`],
  [/^(.+) joined your network$/, (m, tr) => `${tr(m[1])} se conectó a tu red`],
  [/^(.+) was approved$/, (m, tr) => `${tr(m[1])} fue aprobado`],
  [/^(.+) was blocked$/, (m, tr) => `${tr(m[1])} fue bloqueado`],
  [/^(.+) is waiting for approval$/, (m, tr) => `${tr(m[1])} está esperando aprobación`],
  [/^"(.+)" was resolved\.$/, (m, tr) => `Se resolvió «${tr(m[1])}».`],
  [/^(.+)'s safety score (improved|dropped) to (\d+)$/, (m, tr) => `La puntuación de seguridad de ${tr(m[1])} ${m[2] === "improved" ? "mejoró" : "bajó"} a ${m[3]}`],
  [/^It (improved|dropped) from (\d+) to (\d+)\.$/, (m) => `${m[1] === "improved" ? "Mejoró" : "Bajó"} de ${m[2]} a ${m[3]}.`],
  [/^Reason: (.+)\.$/, (m) => `Motivo: ${m[1]}.`],
  [/^Stopped (\d+) dangerous connections?(?: from (.+))?$/, (m, tr) => `Se ${Number(m[1]) === 1 ? "detuvo" : "detuvieron"} ${n(m[1], "conexión peligrosa", "conexiones peligrosas")}${m[2] ? ` de ${tr(m[2])}` : ""}`],
  [/^(.+) tried to reach a known-bad website (\d+) times? this hour\.$/, (m, tr) => `${tr(m[1])} intentó entrar en un sitio web peligroso conocido ${n(m[2], "vez", "veces")} en esta hora.`],
  [/^Example: (.+)\.$/, (m) => `Ejemplo: ${m[1]}.`],

  // Protection
  [/^All (\d+) of your devices are protected\.$/, (m) => (Number(m[1]) === 1 ? "Tu único dispositivo está protegido." : `Tus ${m[1]} dispositivos están protegidos.`)],
  [/^None of your (\d+) devices are using Home Radar's protection yet\.$/, (m) => `Ninguno de tus ${m[1]} dispositivos usa todavía la protección de Home Radar.`],
  [/^(\d+) of your (\d+) devices are protected\.$/, (m) => `${m[1]} de tus ${m[2]} dispositivos ${Number(m[1]) === 1 ? "está protegido" : "están protegidos"}.`],
  [/^(\d+) of (\d+) devices? (?:is|are) protected\.$/, (m) => `${m[1]} de ${n(m[2], "dispositivo", "dispositivos")} ${Number(m[1]) === 1 ? "está protegido" : "están protegidos"}.`],
  [/^(\d+) devices? (?:isn't|aren't) protected yet\.$/, (m) => (Number(m[1]) === 1 ? "1 dispositivo aún no está protegido." : `${m[1]} dispositivos aún no están protegidos.`)],

  // Internet health
  [/^Your internet was slow for (.+) starting at (.+)$/, (m, tr) => `Tu internet estuvo lento durante ${tr(m[1])} desde las ${m[2]}`],
  [/^Your internet (has been|was) down for (.+) at (.+)$/, (m, tr) => `Tu internet ${m[1] === "was" ? "estuvo" : "lleva"} caído ${tr(m[2])} a las ${m[3]}`],
  [/^(\d+) hours?(?: (\d+) minutes?)?$/, (m) => n(m[1], "hora", "horas") + (m[2] ? ` ${n(m[2], "minuto", "minutos")}` : "")],
  [/^(\d+) minutes?$/, (m) => n(m[1], "minuto", "minutos")],
];
