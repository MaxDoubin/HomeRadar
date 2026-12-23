import { readFileSync } from "node:fs";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { setLanguage, translateTo } from "./i18n";
import { deviceLabel } from "./dnsApi";
import { translateBackend as tb, tServer } from "./backendText";

afterEach(() => setLanguage("en"));

// Every English string below is one the backend writes. This file checks the wording and
// the rules; src/lib/backendSentences.test.js checks that nothing the backend writes is missed.

// What the API sends beside a sentence, so the translator knows whose words a name is.
const PLUG = { custom_name: null, vendor: "Espressif Inc.", vendor_name: "Espressif", device_type: "iot_device", display_name: "Espressif smart device" };
const CONSOLE = { custom_name: null, vendor: "Nintendo Co.,Ltd", vendor_name: "Nintendo", device_type: "game_console", display_name: "Nintendo game console" };
const PRINTER = { custom_name: null, vendor: "Hewlett Packard", vendor_name: "HP", device_type: "printer", display_name: "HP printer" };
const HIDDEN = { custom_name: null, vendor: null, device_type: "phone", display_name: "Phone (private address)", uses_private_address: true };
const named = (custom_name, device = {}) => ({ ...device, custom_name, display_name: custom_name });

describe("translateBackend in English", () => {
  it("returns backend text unchanged", () => {
    expect(tb("New device connected")).toBe("New device connected");
    expect(tb("All 4 of your devices are protected.")).toBe("All 4 of your devices are protected.");
  });
});

describe("translateBackend in Spanish", () => {
  beforeEach(() => setLanguage("es"));

  it("translates fixed alert titles", () => {
    expect(tb("New device connected")).toBe("Se conectó un dispositivo nuevo");
    expect(tb("New device waiting for approval")).toBe("Un dispositivo nuevo espera tu aprobación");
    expect(tb("Many Wi-Fi disconnect frames seen")).toBe("Se detectaron muchos intentos de desconexión del Wi-Fi");
    expect(tb("Sending more data than usual")).toBe("Envía más datos de lo habitual");
  });

  it("fills numbers and names into alert title patterns", () => {
    expect(tb("Home Radar found 12 devices on your network")).toBe("Home Radar encontró 12 dispositivos en tu red");
    expect(tb("Home Radar found 1 device on your network")).toBe("Home Radar encontró 1 dispositivo en tu red");
    expect(tb("Suspicious connection: 203.0.113.9")).toBe("Conexión sospechosa: 203.0.113.9");
    expect(tb("Blocked a dangerous website: bad.example")).toBe("Se bloqueó un sitio web peligroso: bad.example");
    expect(tb("Unusual activity from Living Room TV")).toBe("Actividad inusual de Living Room TV");
  });

  it("translates warnings about copied names and floods of new devices", () => {
    expect(tb("It uses the same name as Mom's iPhone, but names can be copied, so check that device before you approve this one."))
      .toBe("Usa el mismo nombre que Mom's iPhone, pero los nombres se pueden copiar, así que revisa ese dispositivo antes de aprobar este.");
    expect(tb("This device now calls itself Den TV. Rename it if that is right.")).toBe("Este dispositivo ahora se presenta como Den TV. Cámbiale el nombre si es correcto.");
    const flood = tb("Home Radar found more new devices in one scan than a home normally gets, so it is adding them a few at a time. A real new device can take an hour or more to appear in your list. One device pretending to be many can cause this. If you do not have a lot of visitors, change your Wi-Fi password. New devices that are not in your list yet have no internet, because you approve new devices first.");
    expect(flood).toMatch(/^Home Radar encontró en un solo análisis.*puede tardar una hora o más.*cambia la contraseña de tu Wi-Fi\. Los dispositivos nuevos.*no tienen internet, porque tú apruebas primero los dispositivos nuevos\.$/);
    expect(tb("Many unknown devices appeared at once")).toBe("Aparecieron muchos dispositivos desconocidos a la vez");
  });

  it("never translates a device name the family or the device chose", () => {
    // "Printer", "All" and "Blocked" are dictionary words, but here they are names.
    expect(tb("Printer is waiting for approval")).toBe("Printer espera tu aprobación");
    expect(tb("Unusual activity from All")).toBe("Actividad inusual de All");
    expect(tb("Blocked joined your network")).toBe("Blocked se conectó a tu red");
  });

  it("translates the backend's stand-ins for a nameless device", () => {
    expect(tb("A device was blocked")).toBe("Se bloqueó: un dispositivo");
    expect(tb("Unknown device joined your network")).toBe("Dispositivo desconocido se conectó a tu red");
    expect(tb("Phone (private address) joined the network at 192.168.1.20 (aa:bb:cc:dd:ee:ff) and looks like a phone (80% sure).", HIDDEN))
      .toBe("Teléfono (dirección privada) se conectó a la red en 192.168.1.20 (aa:bb:cc:dd:ee:ff) y parece ser: teléfono (80% de certeza).");
  });

  it("translates new-device descriptions sentence by sentence, keeping unknown notes", () => {
    expect(tb("Home Radar found 3 devices on your network. Review the list and approve the ones you recognize. From now on you'll get an alert when a new device joins."))
      .toBe("Home Radar encontró 3 dispositivos en tu red. Revisa la lista y aprueba los que reconozcas. A partir de ahora recibirás una alerta cuando se conecte un dispositivo nuevo.");
    expect(tb("Espressif iot device joined the network at 192.0.2.137 (24:0A:C4:46:11:02) and looks like a iot device (62% sure). (Simulated for demonstration.)", PLUG))
      .toBe("Dispositivo inteligente Espressif se conectó a la red en 192.0.2.137 (24:0A:C4:46:11:02) y parece ser: dispositivo inteligente (62% de certeza). (Simulado para la demostración.)");
    expect(tb("Kitchen Pi joined the network at 192.168.1.20 (aa:bb:cc:dd:ee:ff) and could not be identified yet. Some free note."))
      .toBe("Kitchen Pi se conectó a la red en 192.168.1.20 (aa:bb:cc:dd:ee:ff) y todavía no se pudo identificar. Some free note.");
    expect(tb("Device (private address) joined the network at 10.0.0.9 (02:11:22:33:44:55) and could not be identified yet. It uses a private (randomized) Wi-Fi address, which phones and laptops do by default. It may be Ana's iPhone reconnecting with a new private address.", { ...HIDDEN, device_type: "unknown", display_name: "Device (private address)" }))
      .toBe("Dispositivo (dirección privada) se conectó a la red en 10.0.0.9 (02:11:22:33:44:55) y todavía no se pudo identificar. Usa una dirección Wi-Fi privada (aleatoria), algo que los teléfonos y las laptops hacen por defecto. Puede ser Ana's iPhone que se volvió a conectar con otra dirección privada.");
    expect(tb("Tablet joined your network and is waiting for approval; it has no internet until you approve it."))
      .toBe("Tablet se conectó a tu red y espera tu aprobación; no tiene internet hasta que lo apruebes.");
  });

  it("translates threat, Wi-Fi and simulated alert descriptions", () => {
    expect(tb("192.168.1.5 contacted 203.0.113.9; AbuseIPDB confidence 90%.")).toBe("192.168.1.5 se comunicó con 203.0.113.9; certeza de AbuseIPDB: 90%.");
    expect(tb("192.0.2.137 contacted 203.0.113.227; demo confidence 98%. (Simulated for demonstration -- no real threat-intel lookup was performed.)"))
      .toBe("192.0.2.137 se comunicó con 203.0.113.227; certeza de demo: 98%. (Simulado para la demostración: no se consultó ninguna lista de amenazas real.)");
    expect(tb("Home Radar saw 34 Wi-Fi disconnect (deauthentication) frames aimed at many devices or broadcast to all of them in a short window (34 in all). This can be ordinary roaming or a router restarting its Wi-Fi, but a sustained burst can also mean something is trying to knock devices off the network. If devices keep dropping, restart the router and check that its Wi-Fi password and firmware are up to date. (Simulated for demonstration.)"))
      .toBe("Home Radar vio 34 órdenes de desconexión de Wi-Fi (desautenticación) dirigidas a muchos dispositivos o a todos a la vez en poco tiempo (34 en total). Puede ser algo normal, como dispositivos que cambian de punto de acceso o un router que reinicia su Wi-Fi, pero una ráfaga sostenida también puede significar que algo intenta sacar dispositivos de la red. Si los dispositivos se siguen desconectando, reinicia el router y revisa que la contraseña del Wi-Fi y el firmware estén al día. (Simulado para la demostración.)");
    expect(tb("laptop tried to reach bad.example, which is on a list of known malware, phishing or scam sites. Home Radar blocked it, so nothing was loaded. If this keeps happening, check that device for unwanted apps or browser extensions."))
      .toBe("laptop intentó entrar a bad.example, que está en una lista de sitios conocidos de malware, phishing o estafas. Home Radar lo bloqueó, así que no se cargó nada. Si sigue pasando, revisa si ese dispositivo tiene aplicaciones o extensiones del navegador que no quieres.");
    expect(tb("In the last hour this device recorded 420 internet lookups, about 6 times its usual 70. If you just switched it on or started using it, this is normal."))
      .toBe("En la última hora este dispositivo hizo 420 consultas a internet, unas 6 veces lo habitual (70). Si acabas de encenderlo o de empezar a usarlo, es normal.");
  });

  it("translates habit explanations, including the \"vs.\" that is not a sentence break", () => {
    expect(tb("Living room camera sent 48 MB around 3 AM, when it is usually almost idle (about 12 KB), and contacted 4 websites it has never used before. Home Radar's habit model rated this hour 0.91 on a 0-1 unusualness scale (alerts start at 0.70)."))
      .toBe("Living room camera envió 48 MB cerca de las 3 a.m., cuando normalmente casi no hace nada (unos 12 KB) y visitó 4 sitios web que nunca había usado. El modelo de hábitos de Home Radar puntuó esta hora con 0.91 en una escala de rareza de 0 a 1 (las alertas empiezan en 0.70).");
    expect(tb("Kids' tablet sent 12x more data than it usually does around noon (1.2 GB vs. about 100 MB). Home Radar's habit model rated this hour 0.75 on a 0-1 unusualness scale (alerts start at 0.70)."))
      .toBe("Kids' tablet envió 12 veces más datos de lo habitual cerca del mediodía (1.2 GB frente a unos 100 MB). El modelo de hábitos de Home Radar puntuó esta hora con 0.75 en una escala de rareza de 0 a 1 (las alertas empiezan en 0.70).");
    expect(tb("TV made 300 DNS requests around midnight, about 5x its usual 60.")).toBe("TV hizo 300 consultas DNS cerca de la medianoche, unas 5 veces sus 60 habituales.");
    // A reason nobody has translated leaves the whole sentence alone rather than half of it.
    expect(tb("TV sent smoke signals around 3 AM.")).toBe("TV sent smoke signals around 3 AM.");
    expect(tb("Nothing out of the ordinary in the hour checked.")).toBe("Nada fuera de lo normal en la hora revisada.");
  });

  it("translates trust-score factors, their details and actions", () => {
    expect(tb("Starting point")).toBe("Punto de partida");
    expect(tb("Every device starts at full health; points come off only for specific, fixable problems."))
      .toBe("Todos los dispositivos empiezan con la puntuación máxima; solo se restan puntos por problemas concretos que se pueden arreglar.");
    expect(tb("Review this device and tap Trust if it is yours")).toBe("Revisa este dispositivo y toca Confiar si es tuyo");
    expect(tb("Blocked from known malware sites 1 time")).toBe("Se le bloqueó la entrada a sitios de malware conocidos 1 vez");
    expect(tb("Blocked from known malware sites 4 times")).toBe("Se le bloqueó la entrada a sitios de malware conocidos 4 veces");
    expect(tb("In the last 24 hours this device tried to reach known malicious sites 4 times; Home Radar stopped each attempt."))
      .toBe("En las últimas 24 horas este dispositivo intentó entrar a sitios maliciosos conocidos 4 veces; Home Radar detuvo cada intento.");
    expect(tb("Contacted flagged sites 2 times")).toBe("Se comunicó con sitios señalados como peligrosos 2 veces");
    expect(tb("Threat intelligence flagged 2 lookups from this device in the last 24 hours."))
      .toBe("Las listas de amenazas señalaron 2 consultas de este dispositivo en las últimas 24 horas.");
    expect(tb("This device contacted 180 different domains in 24 hours.")).toBe("Este dispositivo se comunicó con 180 dominios distintos en 24 horas.");
    expect(tb("Open security alert")).toBe("Alerta de seguridad abierta");
    expect(tb("Open security alerts (3)")).toBe("Alertas de seguridad abiertas (3)");
    expect(tb("3 unresolved alerts about this device.")).toBe("3 alertas sin resolver sobre este dispositivo.");
    expect(tb("1 unresolved alert about this device.")).toBe("1 alerta sin resolver sobre este dispositivo.");
    expect(tb("Out-of-character activity")).toBe("Actividad fuera de lo habitual");
  });

  it("translates exposure factors built from finding titles", () => {
    expect(tb("Network exposure: telnet management exposed")).toBe("Exposición en la red: administración por Telnet expuesta");
    expect(tb("Network exposure: 2 open issues")).toBe("Exposición en la red: 2 problemas abiertos");
    expect(tb("Telnet management exposed; Unidentified device.")).toBe("Administración por Telnet expuesta; Dispositivo sin identificar.");
    expect(tb("Unidentified device.")).toBe("Dispositivo sin identificar.");
    expect(tb("Network exposure: something new")).toBe("Exposición en la red: something new");
    // One unknown finding in the list: the list stays whole.
    expect(tb("Telnet management exposed; Something new.")).toBe("Telnet management exposed; Something new.");
    expect(tb("Disable Telnet and use SSH or the vendor's encrypted management interface."))
      .toBe("Desactiva Telnet y usa SSH o la interfaz de administración cifrada del fabricante.");
  });

  it("translates timeline titles and details", () => {
    expect(tb("Ana's iPhone joined your network")).toBe("Ana's iPhone se conectó a tu red");
    expect(tb("New alert: New device connected")).toBe("Alerta nueva: Se conectó un dispositivo nuevo");
    expect(tb("\"Suspicious connection: 1.2.3.4\" was resolved.")).toBe("Se resolvió “Conexión sospechosa: 1.2.3.4”.");
    expect(tb("Stopped 1 lookup of a dangerous website from Laptop")).toBe("Se detuvo 1 consulta de Laptop a un sitio web peligroso");
    expect(tb("Stopped 5 lookups of dangerous websites")).toBe("Se detuvieron 5 consultas de sitios web peligrosos");
    expect(tb("You blocked 1 device.")).toBe("Bloqueaste 1 dispositivo.");
    expect(tb("You blocked 2 devices.")).toBe("Bloqueaste 2 dispositivos.");
    // Bedtimes, on the household's clock; one o'clock is singular in Spanish.
    expect(tb("Bedtime until 7:00 AM")).toBe("Hora de dormir hasta las 7:00 a.m.");
    expect(tb("Bedtime starts at 1:30 PM")).toBe("La hora de dormir empieza a la 1:30 p.m.");
    expect(tb("Bedtime until 12:15 AM")).toBe("Hora de dormir hasta las 12:15 a.m.");
    expect(tb("Laptop's trust score dropped to 60")).toBe("La puntuación de confianza de Laptop bajó a 60");
    expect(tb("It dropped from 100 to 94. Reason: Blocked from known malware sites 2 times (6 points off)."))
      .toBe("Bajó de 100 a 94. Motivo: se le bloqueó la entrada a sitios de malware conocidos 2 veces (6 puntos menos).");
    expect(tb("It dropped from 100 to 94. Reasons: RTSP video service exposed (5 points off); Open security alert (1 point off)."))
      .toBe("Bajó de 100 a 94. Motivos: servicio de video RTSP expuesto (5 puntos menos); alerta de seguridad abierta (1 punto menos).");
    expect(tb("It improved from 60 to 90. Still lowering it: Open security alert (10 points off)."))
      .toBe("Mejoró de 60 a 90. Lo que todavía le resta puntos: alerta de seguridad abierta (10 puntos menos).");
    expect(tb("Laptop tried to reach a known-bad website 2 times this hour. Example: bad.example. It was blocked before it could cause harm."))
      .toBe("Laptop intentó entrar a un sitio web peligroso conocido 2 veces en esta hora. Ejemplo: bad.example. Se bloqueó antes de que pudiera causar daño.");
  });

  it("translates protection headlines", () => {
    expect(tb("All 4 of your devices are protected.")).toBe("Tus 4 dispositivos están protegidos.");
    expect(tb("None of your 4 devices are using Home Radar's protection yet.")).toBe("Ninguno de tus 4 dispositivos usa todavía la protección de Home Radar.");
    expect(tb("2 of your 4 devices are protected. The rest still need to be pointed at Home Radar."))
      .toBe("2 de tus 4 dispositivos están protegidos. Los demás todavía tienen que apuntar a Home Radar.");
  });

  it("translates internet health headlines and outage summaries", () => {
    expect(tb("Your internet is working normally.")).toBe("Tu internet funciona con normalidad.");
    expect(tb("Your internet is down. Your router is fine, so your internet provider may have a problem."))
      .toBe("Tu internet está caído. Tu router está bien, así que puede que tu proveedor de internet tenga un problema.");
    expect(tb("Your internet was down for 1 hour 5 minutes at 3:07 PM")).toBe("Tu internet estuvo caído durante 1 hora y 5 minutos, desde las 3:07 p.m.");
    expect(tb("Your internet has been down for less than a minute, since 9:00 AM")).toBe("Tu internet lleva menos de un minuto caído, desde las 9:00 a.m.");
    expect(tb("Your internet was slow for 12 minutes starting at 8:15 AM")).toBe("Tu internet estuvo lento durante 12 minutos, desde las 8:15 a.m.");
    // As earlier versions wrote it, in alerts that are still stored.
    expect(tb("Your internet was slow for 12 minutes at 8:15 AM")).toBe("Tu internet estuvo lento durante 12 minutos, desde las 8:15 a.m.");
  });

  it("translates what the family changed (timeline details)", () => {
    expect(tb("Internet access was turned off for this device")).toBe("Se desactivó el acceso a internet de este dispositivo");
    expect(tb("Protection rules for this device were changed")).toBe("Se cambiaron las reglas de protección de este dispositivo");
    expect(tb("A quiet week: nothing needed your attention.")).toBe("Una semana tranquila: nada necesitó tu atención.");
  });

  it("translates the weekly summary", () => {
    expect(tb("3 lookups of dangerous websites stopped this week, and 1 new device joined."))
      .toBe("Esta semana se detuvieron 3 consultas de sitios web peligrosos y se conectó 1 dispositivo nuevo.");
    expect(tb("This week: 5 new devices joined and 3 alerts raised.")).toBe("Esta semana se conectaron 5 dispositivos nuevos y hubo 3 alertas.");
    expect(tb("This week: 1 alert raised.")).toBe("Esta semana hubo 1 alerta.");
    expect(tb("Home Radar stopped 4 lookups of dangerous websites. Most came from Kids' tablet."))
      .toBe("Home Radar detuvo 4 consultas de sitios web peligrosos. La mayoría vino de Kids' tablet.");
    // Descriptions of ours are translated; real names stay as they are.
    expect(tb("9 new devices joined your network: Espressif smart device ×2, Kids device, and 6 more.", [PLUG, named("Kids device")]))
      .toBe("Se conectaron 9 dispositivos nuevos a tu red: Dispositivo inteligente Espressif ×2, Kids device y 6 más.");
    expect(tb("1 ad or tracking request was blocked.")).toBe("Se bloqueó 1 solicitud de anuncios o rastreo.");
    expect(tb("3 alerts raised, 3 still open.")).toBe("3 alertas, 3 siguen abiertas.");
    expect(tb("2 alerts raised, all handled.")).toBe("2 alertas, todas atendidas.");
    expect(tb("Protection settings were changed 1 time.")).toBe("Los ajustes de protección se cambiaron 1 vez.");
    expect(tb("Internet was paused 2 times.")).toBe("El internet se pausó 2 veces.");
    expect(tb("1,204 ad and tracking requests were blocked.")).toBe("Se bloquearon 1,204 solicitudes de anuncios y rastreo.");
  });

  it("translates the router checkup", () => {
    expect(tb("Your router looks fine: its admin page is protected and no apps have opened ports to the internet."))
      .toBe("Tu router se ve bien: su página de administración está protegida y ninguna app ha abierto puertos hacia internet.");
    expect(tb("Found 1 thing to look at on your router.")).toBe("Hay 1 cosa por revisar en tu router.");
    expect(tb("Needs attention soon: Found 3 things to look at on your router, including 2 ports open to the internet."))
      .toBe("Requiere atención pronto. Hay 3 cosas por revisar en tu router, entre ellas 2 puertos abiertos hacia internet.");
    // As earlier versions worded a checkup that is still stored.
    expect(tb("Found 2 thing(s) to look at on your router.")).toBe("Cosas por revisar en tu router: 2.");
    expect(tb("Needs attention soon: Found 3 thing(s) to look at on your router, including 1 port(s) open to the internet."))
      .toBe("Requiere atención pronto. Cosas por revisar en tu router: 3. Puertos abiertos hacia internet: 1.");
    expect(tb("UPnP is turned on")).not.toBe("UPnP is turned on");
    expect(tb("Port 8080 is open to the internet for Garage camera")).toBe("El puerto 8080 está abierto hacia internet para Garage camera");
    expect(tb("Your router forwards TCP port 8080 from the internet to Garage camera (port 80). Anyone on the internet can try to reach that device."))
      .toBe("Tu router reenvía el puerto 8080 (TCP) desde internet hacia Garage camera (puerto 80). Cualquiera en internet puede intentar llegar a ese dispositivo.");
    const steps = "1. Open your router's admin page in a browser (often the address printed on the router's label).\n2. Sign in with your admin account.\n3. Look for 'Port Forwarding', 'Virtual Server' or 'UPnP' menus.\n4. Delete the entry for port 8080 if you do not recognize it.\n5. Turn UPnP off so it does not come back, then restart the device.";
    expect(tb(steps)).toMatch(/^1\. Abre la página de administración[\s\S]*\n4\. Elimina la entrada del puerto 8080 /);
    expect(tb(steps).split("\n")).toHaveLength(5);
    expect(tb("http://192.168.1.1/ answered; https://192.168.1.1/ did not")).toBe("http://192.168.1.1/ respondió; https://192.168.1.1/ no");
    expect(tb("page title: ARCHER AX50")).toBe("título de la página: ARCHER AX50");
    expect(tb("192.168.1.1 advertises an Internet Gateway Device")).toBe("192.168.1.1 se anuncia como puerta de enlace a internet (UPnP)");
  });

  it("translates the list of outside connections", () => {
    expect(tb("Home Radar can make 6 kinds of outside connection; 2 are switched on right now."))
      .toBe("Home Radar puede hacer 6 tipos de conexión externa. Activas en este momento: 2.");
    expect(tb("Ads & trackers list")).toBe("Lista de anuncios y rastreadores");
    expect(tb("Upstream DNS server (1.1.1.1)")).toBe("Servidor DNS externo (1.1.1.1)");
    expect(tb("A normal empty web request. Nothing about your devices.")).toBe("Una solicitud web normal y vacía. Nada sobre tus dispositivos.");
    expect(tb("Weekly email digest")).not.toBe("Weekly email digest");
  });

  it("reads a list of names one known name at a time", () => {
    const device = (display_name, over = {}) => ({ custom_name: null, vendor_name: "Espressif", device_type: "iot_device", display_name, ...over });
    const devices = [device("Lamp, big", { custom_name: "Lamp, big" }), device("Espressif smart device"), device("Lamp", { custom_name: "Lamp" })];
    expect(tb("3 new devices joined your network: Lamp, big, Espressif smart device, Lamp.", devices))
      .toBe("Se conectaron 3 dispositivos nuevos a tu red: Lamp, big, Dispositivo inteligente Espressif, Lamp.");
    expect(tb("1 new device joined your network: Someone else.", devices)).toBe("Se conectó 1 dispositivo nuevo a tu red: Someone else.");
  });

  it("calls a kind of device what the rest of the app calls it", () => {
    const looks = (words) => tb(`Kitchen joined the network at 10.0.0.9 (aa:bb:cc:dd:ee:ff) and looks like ${words}.`);
    expect(looks("a smart device")).toMatch(/parece ser: dispositivo inteligente\.$/);
    expect(looks("an access point")).toMatch(/parece ser: punto de acceso Wi-Fi\.$/);
    expect(looks("a camera")).toMatch(/parece ser: cámara\.$/);
    expect(looks("a TV")).toMatch(/parece ser: TV\.$/);
    // Every word the appliance has for a kind of device (TYPE_NOUNS in backend/insights/naming.py).
    const words = [...readFileSync("../backend/insights/naming.py", "utf8").match(/^TYPE_NOUNS = \{([\s\S]*?)^\}/m)[1].matchAll(/: "([^"]+)"/g)].map((m) => m[1]);
    expect(words.length).toBeGreaterThan(20);
    const same = new Set(["laptop", "router", "TV", "NAS"]); // Spanish says these the same way
    for (const word of words.filter((entry) => !same.has(entry))) expect(looks(`a ${word}`), word).not.toMatch(new RegExp(`: ${word}\\.$`));
  });

  it("translates the simulated malware alert", () => {
    expect(tb("Wi-Fi router tried to reach bad.example, which is on a list of known malware, phishing or scam sites. Home Radar blocked it, so nothing was loaded. (Simulated for demonstration -- no real threat-intel lookup was performed.)"))
      .toMatch(/^Wi-Fi router intentó (?:entrar|llegar) a bad\.example, .+ \(Simulado para la demostración: no se consultó ninguna lista de amenazas real\.\)$/);
  });

  it("explains the lost email password", () => {
    expect(tb("Backups never contain your email password, so Home Radar lost it when a backup was restored. Type it again in Settings so it can send email. Your weekly email is paused until then."))
      .toBe("Las copias de seguridad nunca incluyen la contraseña de tu correo, así que se perdió al restaurar una. Escríbela otra vez en Configuración para que Home Radar pueda enviar correos. Tu correo semanal está en pausa hasta entonces.");
  });

  it("leaves unknown text and non-strings alone", () => {
    expect(tb("Something the backend invented today")).toBe("Something the backend invented today");
    expect(tb("Something new. And another thing; with a list.")).toBe("Something new. And another thing; with a list.");
    expect(tb("")).toBe("");
    expect(tb(null)).toBe(null);
    expect(tb(undefined)).toBe(undefined);
  });
});

describe("translateBackend on the timeline and health pages", () => {
  beforeEach(() => setLanguage("es"));

  it("leaves everything alone in English", () => {
    setLanguage("en");
    expect(tb("Maya's phone was approved")).toBe("Maya's phone was approved");
    expect(tb("Your internet is working normally.")).toBe("Your internet is working normally.");
  });

  it("translates fixed sentences the appliance writes", () => {
    expect(tb("Your internet is working normally.")).toBe("Tu internet funciona con normalidad.");
    expect(tb("not configured")).toBe("sin configurar");
  });

  it("translates what CISA's catalog says about a maker", () => {
    expect(tb("CISA lists no recent actively exploited router issues from TP-Link.")).toMatch(/^CISA no .*routers de TP-Link .*\.$/);
    expect(tb("Espressif makes network chips used inside many brands' products, so it doesn't identify this device's brand. Home Radar doesn't match it against the catalog.")).toMatch(/^Espressif fabrica/);
  });

  it("translates who changed what to block, keeping a person's name", () => {
    expect(tb("Social media is now blocked for everyone at home")).toBe("Redes sociales: bloqueo activado para todos en casa");
    expect(tb("Gambling for Streaming is back to the usual setting")).toBe("Apuestas: Streaming vuelve al ajuste de siempre");
  });

  it("translates every sentence about a changed address, with both addresses in place", () => {
    const text = tb("This computer was at 192.168.1.50 and is now at 192.168.1.60. If this computer is away from home right now, change nothing. To fix it, open your router's settings, find the DNS server 192.168.1.50 and change it to 192.168.1.60.");
    expect(text).toMatch(/^Esta computadora estaba en 192\.168\.1\.50 y ahora está en 192\.168\.1\.60\. /);
    expect(text).toMatch(/busca el servidor DNS 192\.168\.1\.50 y cámbialo a 192\.168\.1\.60\.$/);
    expect(text).not.toMatch(/\b(this|the|your)\b/i);
  });

  it("translates sentences with a name or a number inside, keeping the name as it is", () => {
    expect(tb("Maya's phone joined your network")).toBe("Maya's phone se conectó a tu red");
    expect(tb("Blocked was blocked")).toBe("Se bloqueó: Blocked");
    expect(tb("A device is waiting for approval")).toBe("Un dispositivo espera tu aprobación");
    expect(tb("Stopped 3 lookups of dangerous websites from Smart TV")).toBe("Se detuvieron 3 consultas de Smart TV a sitios web peligrosos");
    expect(tb("Stopped 1 lookup of a dangerous website")).toBe("Se detuvo 1 consulta de un sitio web peligroso");
    expect(tb("Smart TV tried to reach a known-bad website 4 times this hour. Example: bad.example. It was blocked before it could cause harm."))
      .toBe("Smart TV intentó entrar a un sitio web peligroso conocido 4 veces en esta hora. Ejemplo: bad.example. Se bloqueó antes de que pudiera causar daño.");
    expect(tb("It dropped from 90 to 60. Reason: New open port found.")).toBe("Bajó de 90 a 60. Motivo: New open port found.");
    expect(tb("Upstream DNS server (1.1.1.1)")).toBe("Servidor DNS externo (1.1.1.1)");
    expect(tb("Home Radar can make 7 kinds of outside connection; 3 are switched on right now."))
      .toBe("Home Radar puede hacer 7 tipos de conexión externa. Activas en este momento: 3.");
  });

  it("translates an alert title nested inside a timeline sentence", () => {
    expect(tb("New alert: New device connected")).toBe("Alerta nueva: Se conectó un dispositivo nuevo");
    expect(tb("New alert: Suspicious connection: 203.0.113.9")).toBe("Alerta nueva: Conexión sospechosa: 203.0.113.9");
    expect(tb("\"Many Wi-Fi disconnect frames seen\" was resolved.")).toBe("Se resolvió “Se detectaron muchos intentos de desconexión del Wi-Fi”.");
  });

  it("translates the durations inside outage sentences", () => {
    expect(tb("Your internet was down for 1 hour 5 minutes at 3:05 PM")).toBe("Tu internet estuvo caído durante 1 hora y 5 minutos, desde las 3:05 p.m.");
    expect(tb("Your internet was slow for less than a minute starting at 9:00 AM")).toBe("Tu internet estuvo lento durante menos de un minuto, desde las 9:00 a.m.");
    expect(tb("Your internet has been down for 2 minutes, since 9:00 AM")).toBe("Tu internet lleva 2 minutos caído, desde las 9:00 a.m.");
  });

  it("translates the router checkup, including multi-line steps", () => {
    expect(tb("Needs attention soon: Found 2 thing(s) to look at on your router, including 1 port(s) open to the internet."))
      .toBe("Requiere atención pronto. Cosas por revisar en tu router: 2. Puertos abiertos hacia internet: 1.");
    expect(tb("Port 8080 is open to the internet for Front door camera")).toBe("El puerto 8080 está abierto hacia internet para Front door camera");
    const steps = "1. Open your router's admin page in a browser (often the address printed on the router's label).\n2. Sign in with your admin account.\n3. Look for 'Port Forwarding', 'Virtual Server' or 'UPnP' menus.\n4. Delete the entry for port 8080 if you do not recognize it.\n5. Turn UPnP off so it does not come back, then restart the device.";
    expect(tb(steps)).toContain("4. Elimina la entrada del puerto 8080 si no la reconoces.");
    expect(tb(steps).split("\n")).toHaveLength(5);
  });

  it("shows a sentence it does not know exactly as the appliance wrote it", () => {
    expect(tb("Something brand new happened to Maya's phone")).toBe("Something brand new happened to Maya's phone");
    expect(tb("")).toBe("");
    expect(tb(null)).toBe(null);
  });
});

describe("tServer", () => {
  beforeEach(() => setLanguage("en"));

  it("returns the server's sentence untouched in English", () => {
    expect(tServer("Enter 192.168.1.50 as the Preferred DNS and save.", { address: "192.168.1.50" })).toBe("Enter 192.168.1.50 as the Preferred DNS and save.");
    expect(tServer("All 12 of your devices are protected.", { total: 12, covered: 12 })).toBe("All 12 of your devices are protected.");
  });

  it("translates a sentence with a value baked in", () => {
    setLanguage("es");
    expect(tServer("Enter 192.168.1.50 as the Preferred DNS and save.", { address: "192.168.1.50" })).toBe("Escribe 192.168.1.50 como DNS preferido y guarda.");
    expect(tServer("Add 10.0.0.7 and tap Save.", { address: "10.0.0.7" })).toBe("Agrega 10.0.0.7 y toca Guardar.");
    expect(tServer("A known bad website was blocked.")).toBe("Se bloqueó un sitio web peligroso conocido.");
  });

  it("only swaps whole values, so 1 is not found inside 12", () => {
    setLanguage("es");
    expect(tServer("1 of your 12 devices is protected. The rest still need to be pointed at Home Radar.", { total: 12, covered: 1 }))
      .toBe("1 de tus 12 dispositivos está protegido. Los demás todavía tienen que apuntar a Home Radar.");
    expect(tServer("All 3 of your devices are protected.", { total: 3, covered: 3 })).toBe("Tus 3 dispositivos están protegidos.");
    expect(tServer("None of your 3 devices are using Home Radar's protection yet.", { total: 3, covered: 0 })).toBe("Ninguno de tus 3 dispositivos usa todavía la protección de Home Radar.");
  });

  it("keeps the standard port 53 when the appliance listens on 5353", () => {
    setLanguage("es");
    const note = "Home Radar is listening for DNS on port 5353, not the standard port 53. Routers and phones can only send DNS to port 53, so they can't use it yet. Ask whoever set up the appliance to run it on port 53, or forward port 53 to port 5353 on this machine.";
    const out = tServer(note, { port: 5353 });
    expect(out).toContain("en el puerto 5353, no en el puerto estándar 53.");
    expect(out).toContain("al puerto 5353 de esta máquina");
  });

  it("translates the phrase the server uses when it has no address", () => {
    setLanguage("es");
    expect(tServer("Add this appliance's IP address and tap Save.", { address: "this appliance's IP address" })).toBe("Agrega la dirección IP del equipo de Home Radar y toca Guardar.");
  });

  it("answers in the language it is given, whatever the dashboard uses (the rescue card)", () => {
    const step = "Find the DNS settings, usually under Internet, WAN, LAN or DHCP, where this appliance's IP address was typed in.";
    const vars = { address: "this appliance's IP address" };
    const english = (text, values) => translateTo("en", text, values);
    expect(tServer(step, vars, english)).toBe(step);
    setLanguage("en");
    expect(tServer(step, vars, (text, values) => translateTo("es", text, values))).toMatch(/donde se escribió la dirección IP del equipo de Home Radar\.$/);
    setLanguage("es");
  });

  it("falls back to the server's own words when there is no entry", () => {
    setLanguage("es");
    expect(tServer("A brand new sentence about 192.168.1.50.", { address: "192.168.1.50" })).toBe("A brand new sentence about 192.168.1.50.");
    expect(tServer("", { address: "x" })).toBe("");
    expect(tServer(null)).toBe(null);
  });
});

describe("what makes a sentence Spanish and a name not", () => {
  beforeEach(() => setLanguage("es"));

  it("treats an entry with placeholders as a sentence shape, most telling shape first", () => {
    expect(tb("Simulated: Kids' tablet joined your network")).toBe("Simulado: Kids' tablet se conectó a tu red");
    expect(tb("Simulated: Safe search was turned on for the kids' devices")).toBe("Simulado: Se activó la búsqueda segura en los dispositivos de los niños");
    expect(tb("New alert: Port 8080 is open to the internet for A device")).toBe("Alerta nueva: El puerto 8080 está abierto hacia internet para un dispositivo");
    expect(tb("Weekly digest could not be sent: Couldn't connect to smtp.example.com")).toBe("No se pudo enviar el resumen semanal: No se pudo conectar con smtp.example.com");
  });

  it("fits the backend's stand-ins into the sentence but keeps every real name", () => {
    expect(tb("a device on your network tried to reach bad.example, which is on a list of known malware, phishing or scam sites. Home Radar blocked it, so nothing was loaded. (Simulated for demonstration -- no real threat-intel lookup was performed.)")).toMatch(/^Un dispositivo de tu red intentó (?:entrar|llegar) a bad\.example, /);
    expect(tb("Stopped 2 lookups of dangerous websites from A device")).toBe("Se detuvieron 2 consultas de un dispositivo a sitios web peligrosos");
    expect(tb("A device was approved")).toBe("Se aprobó: un dispositivo");
    expect(tb("Router was approved")).toBe("Se aprobó: Router");
    expect(tb("Security camera was blocked")).toBe("Se bloqueó: Security camera");
    expect(tb("A device is now called \"Internet paused\"")).toBe("Un dispositivo ahora se llama “Internet paused”");
    expect(tb("Paused internet for Alerts for 1 hour")).toBe("Se pausó el internet de Alerts por 1 hora");
    expect(tb("youtube.com is now always allowed for the whole household")).toBe("youtube.com ahora está siempre permitido para todo el hogar");
  });

  it("names the device type in alerts written before and after the wording was fixed", () => {
    const spanish = "Dispositivo inteligente Espressif se conectó a la red en 192.168.1.9 (24:0A:C4:46:11:02) y parece ser: dispositivo inteligente (62% de certeza).";
    expect(tb("Espressif iot device joined the network at 192.168.1.9 (24:0A:C4:46:11:02) and looks like a iot device (62% sure).", PLUG)).toBe(spanish);
    expect(tb("Espressif IoT device joined the network at 192.168.1.9 (24:0A:C4:46:11:02) and looks like an IoT device (62% sure).", PLUG)).toBe(spanish);
    expect(tb("NAS joined the network at 192.168.1.9 (24:0A:C4:46:11:02) and looks like a NAS.")).toBe("NAS se conectó a la red en 192.168.1.9 (24:0A:C4:46:11:02) y parece ser: almacenamiento en red (NAS).");
  });

  it("writes hours the way the rest of the app does", () => {
    expect(tb("Bedtime until 7:00 AM")).toBe("Hora de dormir hasta las 7:00 a.m.");
    expect(tb("Bedtime starts at 1:30 PM")).toBe("La hora de dormir empieza a la 1:30 p.m.");
    expect(tb("Bedtime starts at 12:30 PM")).toBe("La hora de dormir empieza a las 12:30 p.m.");
  });

  it("only takes a number where a sentence has a number", () => {
    expect(tb("Stopped many lookups of dangerous websites")).toBe("Stopped many lookups of dangerous websites");
    expect(tb("Port forwarding is open to the internet for TV")).toBe("Port forwarding is open to the internet for TV");
  });

  it("gives back absurdly long text untouched", () => {
    const long = `${"x".repeat(5000)} was approved`;
    expect(tb(long)).toBe(long);
  });
});

describe("whose words a name is", () => {
  beforeEach(() => setLanguage("es"));

  it("translates a description Home Radar made up for this very device", () => {
    expect(tb("Nintendo game console was approved", CONSOLE)).toBe("Se aprobó: consola de videojuegos Nintendo");
    expect(tb("Phone (private address) was blocked", HIDDEN)).toBe("Se bloqueó: teléfono (dirección privada)");
    expect(tb("Nintendo game console joined your network", CONSOLE)).toBe("Consola de videojuegos Nintendo se conectó a tu red");
    // A stored sentence can hold what the device was called before its kind was known.
    expect(tb("Nintendo device was approved", CONSOLE)).toBe("Se aprobó: dispositivo Nintendo");
  });

  it("gives the description its article where Spanish needs one", () => {
    expect(tb("Stopped 4 lookups of dangerous websites from Espressif smart device", PLUG)).toBe("Se detuvieron 4 consultas del dispositivo inteligente Espressif a sitios web peligrosos");
    expect(tb("HP printer's trust score dropped to 60", PRINTER)).toBe("La puntuación de confianza de la impresora HP bajó a 60");
    expect(tb("Paused the internet on Nintendo game console for 15 minutes", CONSOLE)).toBe("Se pausó el internet en la consola de videojuegos Nintendo por 15 minutos");
    expect(tb("example.com is now allowed for a while on Espressif smart device", PLUG)).toBe("example.com está permitido por un tiempo en el dispositivo inteligente Espressif");
    expect(tb("Espressif smart device's guest pass was ended early", PLUG)).toBe("Se terminó antes de tiempo el pase de invitado: dispositivo inteligente Espressif");
    expect(tb("Unusual activity from Unknown device")).toBe("Actividad inusual del dispositivo desconocido");
    expect(tb("Stopped 4 lookups of dangerous websites from Kids' tablet", named("Kids' tablet"))).toBe("Se detuvieron 4 consultas de Kids' tablet a sitios web peligrosos");
  });

  it("keeps a chosen name that only looks like a description", () => {
    for (const name of ["Kids smart device", "Living room iot device", "Phone (private address)", "Espressif smart device", "Nintendo game console"]) {
      expect(tb(`${name} was blocked`, named(name, PLUG))).toBe(`Se bloqueó: ${name}`);
      expect(tb(`Stopped 2 lookups of dangerous websites from ${name}`, named(name, CONSOLE))).toBe(`Se detuvieron 2 consultas de ${name} a sitios web peligrosos`);
      expect(tb(`${name} was approved`, { hostname: name, vendor: "Espressif", display_name: name })).toBe(`Se aprobó: ${name}`);
    }
    // With nothing known about the device, a name is a name.
    expect(tb("Kids smart device was blocked")).toBe("Se bloqueó: Kids smart device");
    expect(tb("Kids smart device was blocked", PLUG)).toBe("Se bloqueó: Kids smart device");
  });

  it("copies odd names letter by letter", () => {
    for (const name of ["{who}", "$& $1", "{count} devices", "TV; DROP", "de {who}"]) {
      expect(tb(`${name} was blocked`, named(name))).toBe(`Se bloqueó: ${name}`);
      expect(tb(`Stopped 2 lookups of dangerous websites from ${name}`, named(name))).toBe(`Se detuvieron 2 consultas de ${name} a sitios web peligrosos`);
    }
  });
});

describe("device names on lists and menus", () => {
  it("words the backend's own descriptions in Spanish and keeps real names", () => {
    setLanguage("es");
    expect(deviceLabel({ id: 1, custom_name: null, vendor: "Espressif", device_type: "iot_device", display_name: "Espressif smart device" })).toBe("Dispositivo inteligente Espressif");
    expect(deviceLabel({ id: 1, vendor: "Acme", device_type: "unknown", display_name: "Acme device" })).toBe("Dispositivo Acme");
    expect(deviceLabel({ id: 1, custom_name: "Kids' tablet", display_name: "Kids' tablet" })).toBe("Kids' tablet");
    expect(deviceLabel({ id: 9 })).toBe("Dispositivo desconocido");
  });
});
