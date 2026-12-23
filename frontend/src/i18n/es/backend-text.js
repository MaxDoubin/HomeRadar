// Spanish for text the BACKEND writes in English: alert titles and descriptions,
// trust-score reasons, exposure findings, timeline items, protection headlines
// and internet-health summaries. Used through translateBackend() in
// src/lib/backendText.js.
//
// The default export holds the fixed sentences (it is merged into the normal
// dictionary, so t() knows them too). `patterns` holds the sentence shapes that
// carry a name, a number or an address: [regex, (match, helpers) => Spanish].
// A pattern may return null to say "not mine", and the text stays in English.
// Helpers: tr() translates a nested piece, name() a device name (only the
// backend's stand-ins such as "Unknown device"; real names are kept), type() a
// device type, all() a list of pieces (null if any is unknown).
const n = (count, one, many) => `${count} ${Number(count) === 1 ? one : many}`;
const times = (count) => n(count, "vez", "veces");
// "around 3 AM" / "around noon" as the backend's habit model words it.
const around = (hour) => (hour === "midnight" ? "sobre la medianoche" : hour === "noon" ? "sobre el mediodía" : `sobre las ${hour}`);

export default {
  // Alerts
  "Home Radar's address changed": "La dirección de Home Radar cambió",
  "Then turn Wi-Fi off and back on, on all your devices.": "Luego apaga y enciende el Wi-Fi en tus dispositivos.",
  "When that is done, open Protection in Home Radar and choose \"Yes, I moved it\".": "Cuando termines, abre Protección en Home Radar y elige «Sí, ya lo cambié».",
  "It is also using a different connection than before (cable or Wi-Fi).": "También usa una conexión distinta a la de antes (cable o Wi-Fi).",
  "Going back to that one fixes it too.": "Volver a la anterior también lo arregla.",
  "This is a different network than before.": "Esta es una red distinta a la de antes.",
  "If this computer is away from home right now, change nothing.": "Si esta computadora está fuera de casa en este momento, no cambies nada.",
  "If this computer is away from home or using a VPN, change nothing: bring it back home or turn the VPN off.": "Si esta computadora está fuera de casa o usa una VPN, no cambies nada: tráela de vuelta a casa o apaga la VPN.",
  "New device connected": "Se conectó un dispositivo nuevo",
  "New device waiting for approval": "Un dispositivo nuevo espera tu aprobación",
  "Many unknown devices appeared at once": "Aparecieron muchos dispositivos desconocidos a la vez",
  "Home Radar found more new devices in one scan than a home normally gets, so it is adding them a few at a time.": "Home Radar encontró en un solo análisis más dispositivos nuevos de los que suele tener un hogar, así que los va agregando poco a poco.",
  "A real new device can take an hour or more to appear in your list.": "Un dispositivo nuevo de verdad puede tardar una hora o más en aparecer en tu lista.",
  "New devices that are not in your list yet have no internet, because you approve new devices first.": "Los dispositivos nuevos que todavía no están en tu lista no tienen internet, porque tú apruebas primero los dispositivos nuevos.",
  "One device pretending to be many can cause this.": "Puede ser un solo dispositivo que se hace pasar por muchos.",
  "If you do not have a lot of visitors, change your Wi-Fi password.": "Si no tienes muchas visitas, cambia la contraseña de tu Wi-Fi.",
  "A scan is already running. Try again in a minute.": "Ya hay un análisis en curso. Inténtalo de nuevo en un minuto.",

  // Health warnings (backend/maintenance.py)
  "database integrity check failed": "la comprobación de la base de datos encontró un problema",
  "less than 500 MB disk space remains": "quedan menos de 500 MB de espacio en disco",
  "DNS is enabled but no downloaded blocklist is present": "El DNS está activado, pero no hay ninguna lista de bloqueo descargada",
  "The blocklist hasn't been downloaded yet": "La lista de bloqueo todavía no se ha descargado",
  "The last blocklist update failed and no blocklist is loaded": "Falló la última actualización y no hay ninguna lista de bloqueo cargada",
  "Home Radar has not finished looking for devices for several minutes, so new devices may be missing. Restart Home Radar.": "Home Radar lleva varios minutos sin terminar de buscar dispositivos, así que pueden faltar dispositivos nuevos. Reinicia Home Radar.",
  "Many Wi-Fi disconnect frames seen": "Se detectaron muchos intentos de desconexión del Wi-Fi",
  "This device may be using its own encrypted DNS": "Este dispositivo podría estar usando su propio DNS cifrado",
  "This device may be using its own encrypted DNS, which skips Home Radar's protection. To fix it, turn off 'Secure DNS', 'Private DNS' or 'DNS over HTTPS' in the browser or in the device's network settings, or turn on blocking of public encrypted DNS in Home Radar.":
    "Este dispositivo podría estar usando su propio DNS cifrado, lo que se salta la protección de Home Radar. Para arreglarlo, desactiva «DNS seguro», «DNS privado» o «DNS sobre HTTPS» en el navegador o en los ajustes de red del dispositivo, o activa el bloqueo de DNS cifrados públicos en Home Radar.",
  "Busier than usual online": "Más actividad en internet de lo habitual",
  "Contacting more websites than usual": "Visita más sitios web de lo habitual",
  "Sending more data than usual": "Envía más datos de lo habitual",
  "If you just switched it on or started using it, this is normal.": "Si acabas de encenderlo o de empezar a usarlo, es normal.",
  "Review the list and approve the ones you recognize; you will only be alerted about new devices from now on.":
    "Revisa la lista y aprueba los que reconozcas; a partir de ahora solo recibirás avisos de dispositivos nuevos.",
  "It uses a private (randomized) Wi-Fi address, which phones and laptops do by default.":
    "Usa una dirección Wi-Fi privada (aleatoria), algo que los teléfonos y portátiles hacen por defecto.",
  "This can be ordinary roaming or a router restarting its Wi-Fi, but a sustained burst can also mean something is trying to knock devices off the network.":
    "Puede ser algo normal, como dispositivos cambiando de punto de acceso o un router reiniciando su Wi-Fi, pero una ráfaga sostenida también puede significar que algo intenta expulsar dispositivos de la red.",
  "If devices keep dropping, restart the router and check that its Wi-Fi password and firmware are up to date.":
    "Si los dispositivos siguen desconectándose, reinicia el router y comprueba que la contraseña del Wi-Fi y el firmware estén al día.",
  "Home Radar blocked it, so nothing was loaded.": "Home Radar lo bloqueó, así que no se cargó nada.",
  "If this keeps happening, check that device for unwanted apps or browser extensions.":
    "Si sigue pasando, revisa ese dispositivo en busca de aplicaciones o extensiones del navegador no deseadas.",
  "Nothing out of the ordinary in the hour checked.": "Nada fuera de lo normal en la hora revisada.",
  "(Simulated for demonstration.)": "(Simulado para la demostración.)",
  "(Simulated for demonstration -- no real threat-intel lookup was performed.)":
    "(Simulado para la demostración: no se hizo ninguna consulta real de amenazas.)",

  // Trust score reasons
  "Every device starts at full health; points come off only for specific, fixable problems.":
    "Todos los dispositivos empiezan con la puntuación máxima; solo se restan puntos por problemas concretos que se pueden arreglar.",
  "Review this device and tap Trust if it is yours": "Revisa este dispositivo y pulsa Confiar si es tuyo",
  "Check what is running on this device and scan it for malware.": "Revisa qué se está ejecutando en este dispositivo y pásale un antivirus.",
  "Check recent activity on this device and consider blocking it until it is clean.":
    "Revisa la actividad reciente de este dispositivo y plantéate bloquearlo hasta que esté limpio.",
  "Unusually broad network activity": "Actividad de red inusualmente amplia",
  "Check for unfamiliar apps or browser extensions.": "Busca aplicaciones o extensiones del navegador que no reconozcas.",
  "Open security alert": "Alerta de seguridad abierta",
  "Open the alerts, follow the advice, then mark them resolved.": "Abre las alertas, sigue los consejos y luego márcalas como resueltas.",
  "Out-of-character activity": "Actividad fuera de lo habitual",
  "This device is behaving differently from its usual daily pattern.": "Este dispositivo se está comportando distinto a su rutina diaria.",
  "Confirm the activity is expected, then resolve the alert.": "Confirma que la actividad es la esperada y luego resuelve la alerta.",

  // Exposure findings
  "Unencrypted FTP service": "Servicio FTP sin cifrar",
  "FTP can expose credentials and files in clear text.": "FTP puede dejar contraseñas y archivos a la vista, sin cifrar.",
  "Disable FTP or replace it with SFTP.": "Desactiva FTP o cámbialo por SFTP.",
  "Telnet management exposed": "Administración por Telnet expuesta",
  "Telnet sends administration credentials without encryption.": "Telnet envía las contraseñas de administración sin cifrar.",
  "Disable Telnet and use SSH or the vendor's encrypted management interface.":
    "Desactiva Telnet y usa SSH o la interfaz de administración cifrada del fabricante.",
  "Unencrypted web service": "Servicio web sin cifrar",
  "This device answers over HTTP. If it is an admin page, credentials may be exposed.":
    "Este dispositivo responde por HTTP. Si es una página de administración, las contraseñas podrían quedar expuestas.",
  "Prefer HTTPS and disable remote administration when it is not needed.":
    "Usa HTTPS si puedes y desactiva la administración remota cuando no haga falta.",
  "SMB file sharing exposed": "Uso compartido de archivos (SMB) expuesto",
  "File sharing is reachable on the household network and increases lateral-movement risk.":
    "El uso compartido de archivos está al alcance de la red de casa, lo que facilita que un problema pase de un dispositivo a otro.",
  "Install security updates, require authentication, and disable SMBv1.":
    "Instala las actualizaciones de seguridad, exige contraseña y desactiva SMBv1.",
  "RTSP video service exposed": "Servicio de vídeo RTSP expuesto",
  "Camera or media video is reachable on the local network.": "El vídeo de la cámara o del reproductor está al alcance de la red local.",
  "Require a strong unique password and isolate the device on an IoT network if possible.":
    "Ponle una contraseña fuerte y única y, si puedes, aísla el dispositivo en una red para aparatos inteligentes.",
  "Remote Desktop exposed": "Escritorio remoto expuesto",
  "Remote Desktop is reachable from the household LAN.": "El escritorio remoto está al alcance de la red de casa.",
  "Require Network Level Authentication, updates, and a strong account password.":
    "Exige autenticación a nivel de red, mantenlo actualizado y usa una contraseña fuerte.",
  "Unidentified device": "Dispositivo sin identificar",
  "Home Radar cannot confidently identify this device yet.": "Home Radar todavía no puede identificar este dispositivo con seguridad.",
  "Find out whose device this is before you approve it.":
    "Averigua de quién es este dispositivo antes de aprobarlo.",
  "Confirm who owns it. Authorize it only after matching its MAC address.":
    "Confirma de quién es. Apruébalo solo después de comprobar su dirección MAC.",
  "Device awaiting household review": "Dispositivo pendiente de revisión",
  "No household member has authorized or blocked this device.": "Nadie de la casa ha aprobado ni bloqueado este dispositivo.",
  "Review its identity and choose an authorization state.": "Comprueba qué es y decide si confiar en él o bloquearlo.",

  // Timeline
  "A new device showed up. Check that you recognise it.": "Apareció un dispositivo nuevo. Revisa que lo reconozcas.",
  "You said this device is allowed on your network.": "Indicaste que este dispositivo puede estar en tu red.",
  "This device can no longer use your internet connection.": "Este dispositivo ya no puede usar tu conexión a internet.",
  "It has not been approved yet.": "Todavía no se ha aprobado.",
  "An alert was marked as handled": "Una alerta se marcó como atendida",
  "An alert was resolved.": "Se resolvió una alerta.",
  "A protection setting changed": "Cambió un ajuste de protección",
  "A protection setting was changed.": "Se cambió un ajuste de protección.",
  "It was blocked before it could cause harm.": "Se bloqueó antes de que pudiera causar daño.",
  "A quiet week: nothing needed your attention.": "Una semana tranquila: nada necesitó tu atención.",

  // Protection
  "The rest still need to be pointed at Home Radar.": "El resto todavía tiene que apuntar a Home Radar.",
  "Filtering works: normal sites load and known bad sites are blocked.":
    "El filtrado funciona: los sitios normales cargan y los sitios peligrosos conocidos se bloquean.",

  // Internet health
  "No internet checks have run yet.": "Todavía no se ha hecho ninguna revisión del internet.",
  "Your internet is working normally.": "Tu internet funciona con normalidad.",
  "Your internet is down.": "Tu internet está caído.",
  "Your internet is down. Your router can't be reached, so check its power and Wi-Fi.":
    "Tu internet está caído. No se puede llegar a tu router, así que revisa que esté encendido y su Wi-Fi.",
  "Your internet is down. Your router is fine, so your internet provider may have a problem.":
    "Tu internet está caído. Tu router está bien, así que puede que tu proveedor de internet tenga un problema.",
  "Websites are failing to look up addresses. Try switching your upstream DNS server.":
    "No se están encontrando las direcciones de los sitios web. Prueba a cambiar tu servidor DNS externo.",
  "Your internet is slower than usual.": "Tu internet está más lento de lo normal.",
  "Your internet had a brief hiccup. We're keeping an eye on it.":
    "Tu internet tuvo un tropiezo breve. Lo seguimos vigilando.",
  "The router could not be reached, so the problem is likely the router, Wi-Fi or power.":
    "No se pudo llegar al router, así que el problema probablemente sea el router, el Wi-Fi o la corriente.",
  "The router was reachable, so the problem was likely your internet provider.":
    "El router sí respondía, así que el problema probablemente fue tu proveedor de internet.",
  "Websites loaded but name lookups failed, so the DNS server you use was the problem. Switching to a different upstream DNS server in Settings may help.":
    "Los sitios cargaban, pero no se encontraban sus direcciones, así que el problema fue el servidor DNS que usas. Cambiar a otro servidor DNS externo en Configuración puede ayudar.",
  "Your connection was responding much more slowly than usual.":
    "Tu conexión respondía mucho más lento de lo normal.",
  "less than a minute": "menos de un minuto",

  // Things the family changed (backend/db/models.py events)
  "Protection rules for this device were changed":
    "Se cambiaron las reglas de protección de este dispositivo",
  "Internet access was turned off for this device":
    "Se desactivó el acceso a internet de este dispositivo",
  "Internet access was turned back on for this device":
    "Se volvió a activar el acceso a internet de este dispositivo",
  "Security notifications were turned on":
    "Se activaron las notificaciones de seguridad",
  "Security notifications were turned off":
    "Se desactivaron las notificaciones de seguridad",
  "The internet lookup servers were changed":
    "Se cambiaron los servidores de consultas de internet",

  // Router checkup (backend/monitor/router_checkup.py)
  "Home Radar could not work out which device is your router, so nothing was checked.":
    "Home Radar no pudo saber cuál de los dispositivos es tu router, así que no se revisó nada.",
  "Your router looks fine: its admin page is protected and no apps have opened ports to the internet.":
    "Tu router se ve bien: su página de administración está protegida y ninguna app ha abierto puertos hacia internet.",
  "Router admin page is not encrypted":
    "La página de administración del router no está cifrada",
  "Your router's settings page only works over plain HTTP, so anyone on your Wi-Fi could read the admin password when you sign in.":
    "La página de ajustes de tu router solo funciona con HTTP sin cifrar, así que cualquiera en tu Wi-Fi podría leer la contraseña de administrador cuando inicias sesión.",
  "1. Open your router's admin page in a browser (often the address printed on the router's label).\n2. Sign in with your admin account.\n3. Look for a menu called 'Administration', 'Management' or 'Remote management'.\n4. Turn on HTTPS for the admin page if the option exists.\n5. If there is no HTTPS option, check for a router firmware update, and only sign in from a trusted device.":
    "1. Abre la página de administración de tu router en un navegador (la dirección suele venir en la etiqueta del router).\n2. Inicia sesión con tu cuenta de administrador.\n3. Busca un menú llamado “Administration”, “Management” o “Remote management”.\n4. Activa HTTPS para la página de administración, si existe la opción.\n5. Si no hay opción de HTTPS, busca una actualización del software del router e inicia sesión solo desde un dispositivo de confianza.",
  "Router admin page looks like a standard login page":
    "La página de administración del router parece la de fábrica",
  "Your router shows its standard vendor sign-in page. Home Radar never tries to sign in, but many routers ship with a well-known default admin password that attackers try first.":
    "Tu router muestra la página de inicio de sesión estándar del fabricante. Home Radar nunca intenta iniciar sesión, pero muchos routers vienen con una contraseña de administrador de fábrica muy conocida, que es la primera que prueban los atacantes.",
  "1. Open your router's admin page in a browser (often the address printed on the router's label).\n2. Sign in with your admin account.\n3. Find 'Administration', 'System' or 'Password' settings.\n4. Change the admin password to a long, unique one (not the one printed on the router).\n5. Save it in your password manager.":
    "1. Abre la página de administración de tu router en un navegador (la dirección suele venir en la etiqueta del router).\n2. Inicia sesión con tu cuenta de administrador.\n3. Busca los ajustes “Administration”, “System” o “Password”.\n4. Cambia la contraseña de administrador por una larga y única (no la que viene impresa en el router).\n5. Guárdala en tu gestor de contraseñas.",
  "UPnP is turned on":
    "UPnP está activado",
  "UPnP is on; apps can open holes in your firewall without asking. That is convenient for games, but malware or a camera can use it to expose itself to the internet.":
    "UPnP está activado: las apps pueden abrir huecos en tu firewall sin pedir permiso. Es cómodo para los juegos, pero un virus o una cámara pueden usarlo para quedar expuestos a internet.",
  "1. Open your router's admin page in a browser (often the address printed on the router's label).\n2. Sign in with your admin account.\n3. Look for a menu called 'UPnP', 'Advanced' or 'NAT'.\n4. Turn UPnP off unless a game console or app needs it.\n5. Save, then check that your games and apps still work.":
    "1. Abre la página de administración de tu router en un navegador (la dirección suele venir en la etiqueta del router).\n2. Inicia sesión con tu cuenta de administrador.\n3. Busca un menú llamado “UPnP”, “Advanced” o “NAT”.\n4. Desactiva UPnP, a menos que una consola de juegos o una app lo necesite.\n5. Guarda y revisa que tus juegos y apps sigan funcionando.",

  // Outside connections (backend/privacy.py)
  "Nothing about you or your devices. It is a plain download of a public file.":
    "Nada sobre ti ni tus dispositivos. Es solo la descarga de un archivo público.",
  "CISA known-exploited vulnerabilities catalog":
    "Catálogo de CISA de vulnerabilidades explotadas",
  "Downloads the US government list of security flaws that criminals are actively using, to flag risky devices.":
    "Descarga la lista del gobierno de EE. UU. con las fallas de seguridad que los delincuentes están usando, para señalar los dispositivos en riesgo.",
  "AbuseIPDB reputation check":
    "Consulta de reputación en AbuseIPDB",
  "Asks a reputation service whether an internet address your devices talked to is known to be malicious.":
    "Le pregunta a un servicio de reputación si una dirección de internet con la que hablaron tus dispositivos es conocida por ser maliciosa.",
  "Only the outside internet address being checked. Never your devices, names or traffic history.":
    "Solo la dirección de internet externa que se revisa. Nunca tus dispositivos, sus nombres ni tu historial de tráfico.",
  "Remove HOMERADAR_ABUSEIPDB_API_KEY. Without a key this lookup never happens.":
    "Quita HOMERADAR_ABUSEIPDB_API_KEY. Sin una clave, esta consulta nunca se hace.",
  "Weekly email digest":
    "Resumen semanal por correo",
  "Sends your weekly security summary to the email address you chose, through your own mail provider.":
    "Envía tu resumen semanal de seguridad al correo que elegiste, a través de tu propio proveedor de correo.",
  "Internet connection test":
    "Prueba de conexión a internet",
  "Quickly loads a tiny web page to check that your internet is working.":
    "Carga rápidamente una página web muy pequeña para comprobar que tu internet funciona.",
  "A normal empty web request. Nothing about your devices.":
    "Una solicitud web normal y vacía. Nada sobre tus dispositivos.",
  "Set HOMERADAR_HEALTH_PROBE_ENABLED=false (or turn off the whole health check).":
    "Pon HOMERADAR_HEALTH_PROBE_ENABLED=false (o desactiva toda la revisión de salud).",
  "Looks up the address of websites your devices visit, when Home Radar doesn't already know the answer.":
    "Busca la dirección de los sitios web que visitan tus dispositivos cuando Home Radar todavía no la conoce.",
  "The website name being looked up (for example example.com). Not which device asked.":
    "El nombre del sitio web que se consulta (por ejemplo, example.com). No dice qué dispositivo preguntó.",
  "Change the DNS server in Settings. DNS lookups need some upstream server to work.":
    "Cambia el servidor DNS en Configuración. Las consultas DNS necesitan algún servidor externo para funcionar.",
  "Your traffic history or which websites each device visited":
    "Tu historial de tráfico ni los sitios web que visitó cada dispositivo",
  "Your pairing code or access token":
    "Tu código de vinculación ni tu token de acceso",
};

// The backend's stand-ins for a device with no name of its own.
export const names = [
  [/^A device$/, () => "Un dispositivo"],
  [/^Unknown device$/, () => "Dispositivo desconocido"],
  [/^Device \(private address\)$/, () => "Dispositivo (dirección privada)"],
  [/^(.+) \(private address\)$/, (m, { type }) => `${type(m[1])} (dirección privada)`],
];

// One reason from the habit model, e.g. "sent 48 MB around 3 AM, when it is usually almost idle (about 12 KB)".
const SIZE = "([\\d.]+ (?:GB|MB|KB|bytes))";
const HOUR = "(midnight|noon|\\d+ [AP]M)";
const HABIT_REASONS = [
  [new RegExp(`^sent ${SIZE} around ${HOUR}, when it is usually almost idle \\(about ${SIZE}\\)$`),
    (m) => `envió ${m[1]} ${around(m[2])}, cuando normalmente casi no hace nada (unos ${m[3]})`],
  [new RegExp(`^sent (\\d+)x more data than it usually does around ${HOUR} \\(${SIZE} vs\\. about ${SIZE}\\)$`),
    (m) => `envió ${m[1]} veces más datos de lo habitual ${around(m[2])} (${m[3]} frente a unos ${m[4]})`],
  [/^contacted (\d+) websites it has never used before$/, (m) => `contactó con ${m[1]} sitios web que nunca había usado`],
  [/^had (\d+) requests blocked by your filters$/, (m) => `tuvo ${m[1]} solicitudes bloqueadas por tus filtros`],
  [new RegExp(`^made (\\d+) DNS requests around ${HOUR}, when it usually makes almost none$`),
    (m) => `hizo ${m[1]} consultas DNS ${around(m[2])}, cuando normalmente no hace casi ninguna`],
  [new RegExp(`^made (\\d+) DNS requests around ${HOUR}, about (\\d+)x its usual (\\d+)$`),
    (m) => `hizo ${m[1]} consultas DNS ${around(m[2])}, unas ${m[3]} veces sus ${m[4]} habituales`],
];
const habitReason = (text) => {
  for (const [regex, render] of HABIT_REASONS) {
    const match = regex.exec(text);
    if (match) return render(match);
  }
  return null;
};

// A sentence whose only moving parts are values to carry over unchanged:
// tpl("Port {port} is open…", "El puerto {port} está abierto…"). Names in NUMERIC match digits only.
const NUMERIC = new Set(["count", "opened", "port", "internal", "total", "enabled"]);
const escapeRegex = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
function tpl(english, spanish) {
  const fields = [];
  const source = english.split(/\{(\w+)\}/).map((part, index) => {
    if (index % 2 === 0) return escapeRegex(part);
    fields.push(part);
    return NUMERIC.has(part) ? "(\\d+)" : "(.+?)";
  }).join("");
  return [new RegExp(`^${source}$`), (m) => spanish.replace(/\{(\w+)\}/g, (whole, field) => m[fields.indexOf(field) + 1] ?? whole)];
}

const ANOMALY_NOUNS = {
  "internet lookups": "consultas a internet",
  "different websites": "sitios web distintos",
  "bytes of traffic": "bytes de tráfico",
};

export const patterns = [
  // Alerts
  [/^This computer was at (\S+) and is now at (\S+)\.$/, (m) => `Esta computadora estaba en ${m[1]} y ahora está en ${m[2]}.`],
  [/^Any router or device still set to (\S+) can't look up websites, so the internet may seem down at home\.$/,
    (m) => `Ningún router o dispositivo que siga usando ${m[1]} puede consultar sitios web, así que en casa puede parecer que no hay internet.`],
  [/^No other device has used Home Radar yet, so this only matters if your router or a device is set to (\S+)\.$/,
    (m) => `Ningún otro dispositivo ha usado Home Radar todavía, así que esto solo importa si tu router o algún dispositivo usa ${m[1]}.`],
  [/^If it is at home and you have a new router, set the DNS server in the router's settings to (\S+)\.$/,
    (m) => `Si está en casa y tienes un router nuevo, pon ${m[1]} como servidor DNS en la configuración del router.`],
  [/^To fix it, open your router's settings, find the DNS server (\S+) and change it to (\S+)\.$/,
    (m) => `Para arreglarlo, abre la configuración de tu router, busca el servidor DNS ${m[1]} y cámbialo a ${m[2]}.`],
  [/^Home Radar found (\d+) devices? on your network(\.?)$/, (m) => `Home Radar encontró ${n(m[1], "dispositivo", "dispositivos")} en tu red${m[2]}`],
  [/^Suspicious connection: (.+)$/, (m) => `Conexión sospechosa: ${m[1]}`],
  [/^Blocked a dangerous website: (.+)$/, (m) => `Se bloqueó un sitio web peligroso: ${m[1]}`],
  [/^Unusual activity from (.+)$/, (m, { name }) => `Actividad inusual de ${name(m[1])}`],
  [/^(.+) joined your network and is waiting for approval; it has (limited guest access|no internet) until you approve it\.$/,
    (m, { name }) => `${name(m[1])} se conectó a tu red y está esperando aprobación; ${m[2] === "no internet" ? "no tiene internet" : "tiene acceso limitado de invitado"} hasta que lo apruebes.`],
  [/^(.+) joined the network at (\S+) \((\S+)\) and could not be identified yet\.$/,
    (m, { name }) => `${name(m[1])} se conectó a la red en ${m[2]} (${m[3]}) y todavía no se pudo identificar.`],
  [/^(.+) joined the network at (\S+) \((\S+)\) and looks like an? (.+?)(?: \((\d+)% sure\))?\.$/,
    (m, { name, type, lowerFirst }) => `${name(m[1])} se conectó a la red en ${m[2]} (${m[3]}) y parece ser: ${lowerFirst(type(m[4]))}${m[5] ? ` (${m[5]}% de certeza)` : ""}.`],
  [/^It uses the same name as (.+)\. Names can be copied, so check that device before you approve this one\.$/,
    (m) => `Usa el mismo nombre que ${m[1]}. Los nombres se pueden copiar, así que revisa ese dispositivo antes de aprobar este.`],
  [/^This device now calls itself (.+)\. Rename it if that is right\.$/,
    (m) => `Este dispositivo ahora se presenta como ${m[1]}. Cámbiale el nombre si es correcto.`],
  [/^It may be (.+) reconnecting with a new private address\.$/, (m) => `Puede ser ${m[1]} volviendo a conectarse con una nueva dirección privada.`],
  [/^(\S+) contacted (\S+); (.+) confidence (\d+)%\.$/, (m) => `${m[1]} contactó con ${m[2]}; confianza de ${m[3]}: ${m[4]}%.`],
  [/^Home Radar saw (\d+) Wi-Fi disconnect \(deauthentication\) frames (aimed at many devices or broadcast to all of them|from one source) in a short window \((\d+) in all\)\.$/,
    (m) => `Home Radar vio ${m[1]} órdenes de desconexión de Wi-Fi (desautenticación) ${m[2] === "from one source" ? "desde un mismo origen" : "dirigidas a muchos dispositivos o a todos a la vez"} en poco tiempo (${m[3]} en total).`],
  [/^(\S+) tried to reach (\S+) (\d+) times? and was stopped each time; demo confidence (\d+)%\.$/,
    (m) => `${m[1]} intentó conectarse con ${m[2]} ${times(m[3])} y se detuvo cada intento; confianza de demostración: ${m[4]}%.`],
  [/^(.+) tried to reach (\S+), which is on a list of known malware, phishing or scam sites\.$/,
    (m, { name }) => `${name(m[1])} intentó entrar en ${m[2]}, que está en una lista de sitios conocidos de malware, phishing o estafas.`],
  [/^In the last hour this device recorded (\S+) (internet lookups|different websites|bytes of traffic), about (\d+) times its usual (\d+)\.$/,
    (m) => `En la última hora este dispositivo registró ${m[1]} ${ANOMALY_NOUNS[m[2]]}, unas ${m[3]} veces lo habitual (${m[4]}).`],
  [/^Home Radar's habit model rated this hour ([\d.]+) on a 0-1 unusualness scale \(alerts start at ([\d.]+)\)\.$/,
    (m) => `El modelo de hábitos de Home Radar puntuó esta hora con ${m[1]} en una escala de rareza de 0 a 1 (las alertas empiezan en ${m[2]}).`],
  [/^(.+?) ((?:sent|contacted|had|made) .+)\.$/, (m, { name }) => {
    const reasons = m[2].split(", and ").map(habitReason);
    return reasons.every(Boolean) ? `${name(m[1])} ${reasons.join(" y ")}.` : null;
  }],

  // Trust score reasons
  [/^Blocked from known malware sites (\d+) times?$/, (m) => `Bloqueado al intentar entrar en sitios de malware conocidos ${times(m[1])}`],
  [/^In the last 24 hours this device tried to reach known malicious sites (\d+) times?; Home Radar stopped each attempt\.$/,
    (m) => `En las últimas 24 horas este dispositivo intentó entrar en sitios maliciosos conocidos ${times(m[1])}; Home Radar detuvo cada intento.`],
  [/^Contacted flagged sites (\d+) times?$/, (m) => `Contactó con sitios señalados como peligrosos ${times(m[1])}`],
  [/^Threat intelligence flagged (\d+) lookups from this device in the last 24 hours\.$/,
    (m) => `Las listas de amenazas señalaron ${n(m[1], "consulta", "consultas")} de este dispositivo en las últimas 24 horas.`],
  [/^This device contacted (\d+) different domains in 24 hours\.$/, (m) => `Este dispositivo contactó con ${m[1]} dominios distintos en 24 horas.`],
  [/^Open security alerts \((\d+)\)$/, (m) => `Alertas de seguridad abiertas (${m[1]})`],
  [/^(\d+) unresolved alerts? about this device\.$/, (m) => `${n(m[1], "alerta sin resolver", "alertas sin resolver")} sobre este dispositivo.`],
  [/^Network exposure: (\d+) open issues$/, (m) => `Exposición en la red: ${m[1]} problemas abiertos`],
  [/^Network exposure: (.+)$/, (m, { tr, upperFirst, lowerFirst }) => `Exposición en la red: ${lowerFirst(tr(upperFirst(m[1])))}`],
  // "Label: -3" as stored in the score history.
  [/^(.+): ([+-]\d+)$/, (m, { all }) => { const label = all([m[1]]); return label ? `${label[0]}: ${m[2]}` : null; }],

  // Weekly summary (backend/timeline.py)
  [/^(\d+) dangerous connections? stopped this week(?:, and (\d+) new devices? joined)?\.$/,
    (m) => `Esta semana se ${Number(m[1]) === 1 ? "detuvo" : "detuvieron"} ${n(m[1], "conexión peligrosa", "conexiones peligrosas")}${m[2] ? ` y se ${Number(m[2]) === 1 ? "unió" : "unieron"} ${n(m[2], "dispositivo nuevo", "dispositivos nuevos")}` : ""}.`],
  [/^This week: (?:(\d+) new devices? joined)?(?: and )?(?:(\d+) alerts? raised)?\.$/, (m) => {
    const parts = [];
    if (m[1]) parts.push(`se ${Number(m[1]) === 1 ? "unió" : "unieron"} ${n(m[1], "dispositivo nuevo", "dispositivos nuevos")}`);
    if (m[2]) parts.push(`hubo ${n(m[2], "alerta", "alertas")}`);
    return parts.length ? `Esta semana: ${parts.join(" y ")}.` : null;
  }],
  [/^Home Radar stopped (\d+) dangerous connections?\.$/, (m) => `Home Radar detuvo ${n(m[1], "conexión peligrosa", "conexiones peligrosas")}.`],
  [/^Most came from (.+)\.$/, (m, { name }) => `La mayoría vino de ${name(m[1])}.`],
  [/^(\d+) new devices? joined your network(?:: (.+))?\.$/,
    (m) => `${Number(m[1]) === 1 ? "Se unió" : "Se unieron"} ${n(m[1], "dispositivo nuevo", "dispositivos nuevos")} a tu red${m[2] ? `: ${m[2]}` : ""}.`],
  [/^(\d+) devices? blocked from your network\.$/, (m) => `${n(m[1], "dispositivo bloqueado", "dispositivos bloqueados")} en tu red.`],
  [/^(\d+) alerts? raised, (?:(\d+) still open|all handled)\.$/,
    (m) => `${n(m[1], "alerta", "alertas")}, ${m[2] ? (Number(m[2]) === 1 ? "1 sigue abierta" : `${m[2]} siguen abiertas`) : "todas atendidas"}.`],
  [/^Protection settings were changed (\d+) times?\.$/, (m) => `Los ajustes de protección se cambiaron ${times(m[1])}.`],
  [/^Internet was paused (\d+) times?\.$/, (m) => `El internet se pausó ${times(m[1])}.`],
  [/^(\d+) changes? in device safety scores worth a look\.$/,
    (m) => `${n(m[1], "cambio", "cambios")} en las puntuaciones de seguridad de los dispositivos que conviene mirar.`],
  [/^([\d,]+) ad and tracking requests were blocked\.$/, (m) => `Se bloquearon ${m[1]} solicitudes de anuncios y rastreo.`],

  // Timeline
  [/^New alert: (.+)$/, (m, { tr }) => `Nueva alerta: ${tr(m[1])}`],
  [/^(.+) joined your network$/, (m, { name }) => `${name(m[1])} se conectó a tu red`],
  [/^(.+) was approved$/, (m, { name }) => `${name(m[1])} fue aprobado`],
  [/^(.+) was blocked$/, (m, { name }) => `${name(m[1])} fue bloqueado`],
  [/^(.+) is waiting for approval$/, (m, { name }) => `${name(m[1])} está esperando aprobación`],
  [/^"(.+)" was resolved\.$/, (m, { tr }) => `Se resolvió «${tr(m[1])}».`],
  [/^(.+)'s safety score (improved|dropped) to (\d+)$/, (m, { name }) => `La puntuación de seguridad de ${name(m[1])} ${m[2] === "improved" ? "mejoró" : "bajó"} a ${m[3]}`],
  [/^It (improved|dropped) from (\d+) to (\d+)\.$/, (m) => `${m[1] === "improved" ? "Mejoró" : "Bajó"} de ${m[2]} a ${m[3]}.`],
  [/^Reason: (.+)\.$/, (m, { tr }) => `Motivo: ${m[1].split("; ").map(tr).join("; ")}.`],
  [/^Stopped (\d+) dangerous connections?(?: from (.+))?$/, (m, { name }) => `Se ${Number(m[1]) === 1 ? "detuvo" : "detuvieron"} ${n(m[1], "conexión peligrosa", "conexiones peligrosas")}${m[2] ? ` de ${name(m[2])}` : ""}`],
  [/^(.+) tried to reach a known-bad website (\d+) times? this hour\.$/, (m, { name }) => `${name(m[1])} intentó entrar en un sitio web peligroso conocido ${times(m[2])} en esta hora.`],
  [/^Example: (.+)\.$/, (m) => `Ejemplo: ${m[1]}.`],

  // Protection
  [/^All (\d+) of your devices are protected\.$/, (m) => (Number(m[1]) === 1 ? "Tu único dispositivo está protegido." : `Tus ${m[1]} dispositivos están protegidos.`)],
  [/^Home Radar's address changed from (\S+) to (\S+), so devices that still use the old one can't look up websites\.$/,
    (m) => `La dirección de Home Radar cambió de ${m[1]} a ${m[2]}, así que los dispositivos que todavía usan la anterior no pueden consultar sitios web.`],
  [/^None of your (\d+) devices are using Home Radar's protection yet\.$/, (m) => `Ninguno de tus ${m[1]} dispositivos usa todavía la protección de Home Radar.`],
  [/^(\d+) of your (\d+) devices are protected\.$/, (m) => `${m[1]} de tus ${m[2]} dispositivos ${Number(m[1]) === 1 ? "está protegido" : "están protegidos"}.`],

  // Internet health
  [/^Your internet was slow for (.+?) (?:starting )?at (.+)$/, (m, { tr }) => `Tu internet estuvo lento durante ${tr(m[1])} desde las ${m[2]}`],
  [/^Your internet (has been|was) down for (.+) at (.+)$/, (m, { tr }) => `Tu internet ${m[1] === "was" ? "estuvo" : "lleva"} caído ${tr(m[2])} a las ${m[3]}`],
  [/^(\d+) hours?(?: (\d+) minutes?)?$/, (m) => n(m[1], "hora", "horas") + (m[2] ? ` ${n(m[2], "minuto", "minutos")}` : "")],
  [/^(\d+) minutes?$/, (m) => n(m[1], "minuto", "minutos")],

  // Router checkup (backend/monitor/router_checkup.py)
  [/^(Needs attention soon: )?Found (\d+) thing\(s\) to look at on your router(?:, including (\d+) port\(s\) open to the internet)?\.$/,
    (m) => `${m[1] ? "Requiere atención pronto. " : ""}Cosas por revisar en tu router: ${m[2]}.${m[3] ? ` Puertos abiertos hacia internet: ${m[3]}.` : ""}`],
  tpl("Port {port} is open to the internet for {who}", "El puerto {port} está abierto hacia internet para {who}"),
  tpl("Your router forwards {protocol} port {port} from the internet to {who} (port {internal}). Anyone on the internet can try to reach that device.",
    "Tu router reenvía el puerto {port} ({protocol}) desde internet hacia {who} (puerto {internal}). Cualquiera en internet puede intentar llegar a ese dispositivo."),
  tpl("1. Open your router's admin page in a browser (often the address printed on the router's label).\n2. Sign in with your admin account.\n3. Look for 'Port Forwarding', 'Virtual Server' or 'UPnP' menus.\n4. Delete the entry for port {port} if you do not recognise it.\n5. Turn UPnP off so it does not come back, then restart the device.",
    "1. Abre la página de administración de tu router en un navegador (la dirección suele venir en la etiqueta del router).\n2. Inicia sesión con tu cuenta de administrador.\n3. Busca los menús “Port Forwarding”, “Virtual Server” o “UPnP”.\n4. Elimina la entrada del puerto {port} si no la reconoces.\n5. Desactiva UPnP para que no vuelva a aparecer y luego reinicia el dispositivo."),
  tpl("http://{address}/ answered; https://{other}/ did not", "http://{address}/ respondió; https://{other}/ no"),
  tpl("page title: {text}", "título de la página: {text}"),
  tpl("{address} advertises an Internet Gateway Device", "{address} se anuncia como puerta de enlace a internet (UPnP)"),

  // Outside connections (backend/privacy.py)
  tpl("Home Radar can make {total} kinds of outside connection; {enabled} are switched on right now.",
    "Home Radar puede hacer {total} tipos de conexión externa. Activas en este momento: {enabled}."),
  tpl("Ad and tracker blocklist ({host})", "Lista de bloqueo de anuncios y rastreadores ({host})"),
  tpl("Upstream DNS server ({host})", "Servidor DNS externo ({host})"),
];
