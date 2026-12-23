import { readFileSync } from "node:fs";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { setLanguage } from "./i18n";
import { translateBackend as tb } from "./backendText";

afterEach(() => setLanguage("en"));

// Every English string below is one the backend produces today (see
// backend/discovery/scan_runner.py, monitor/trust_scoring.py, monitor/habits.py,
// monitor/exposure_audit.py, monitor/router_checkup.py, timeline.py, protection.py,
// privacy.py, monitor/internet_health.py).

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

  it("never translates a device name the family or the device chose", () => {
    // "Printer", "All" and "Blocked" are dictionary words, but here they are names.
    expect(tb("Printer is waiting for approval")).toBe("Printer está esperando aprobación");
    expect(tb("Unusual activity from All")).toBe("Actividad inusual de All");
    expect(tb("Blocked joined your network")).toBe("Blocked se conectó a tu red");
  });

  it("translates the backend's stand-ins for a nameless device", () => {
    expect(tb("A device was blocked")).toBe("Un dispositivo fue bloqueado");
    expect(tb("Unknown device joined your network")).toBe("Dispositivo desconocido se conectó a tu red");
    expect(tb("Phone (private address) joined the network at 192.168.1.20 (aa:bb:cc:dd:ee:ff) and looks like a phone (80% sure)."))
      .toBe("Teléfono (dirección privada) se conectó a la red en 192.168.1.20 (aa:bb:cc:dd:ee:ff) y parece ser: teléfono (80% de certeza).");
  });

  it("translates new-device descriptions sentence by sentence, keeping unknown notes", () => {
    expect(tb("Home Radar found 3 devices on your network. Review the list and approve the ones you recognize; you will only be alerted about new devices from now on."))
      .toBe("Home Radar encontró 3 dispositivos en tu red. Revisa la lista y aprueba los que reconozcas; a partir de ahora solo recibirás avisos de dispositivos nuevos.");
    expect(tb("Espressif iot device joined the network at 192.0.2.137 (24:0A:C4:46:11:02) and looks like a iot device (62% sure). (Simulated for demonstration.)"))
      .toBe("Espressif iot device se conectó a la red en 192.0.2.137 (24:0A:C4:46:11:02) y parece ser: dispositivo inteligente (62% de certeza). (Simulado para la demostración.)");
    expect(tb("Kitchen Pi joined the network at 192.168.1.20 (aa:bb:cc:dd:ee:ff) and could not be identified yet. Some free note."))
      .toBe("Kitchen Pi se conectó a la red en 192.168.1.20 (aa:bb:cc:dd:ee:ff) y todavía no se pudo identificar. Some free note.");
    expect(tb("Device (private address) joined the network at 10.0.0.9 (02:11:22:33:44:55) and could not be identified yet. It uses a private (randomized) Wi-Fi address, which phones and laptops do by default. It may be Ana's iPhone reconnecting with a new private address."))
      .toBe("Dispositivo (dirección privada) se conectó a la red en 10.0.0.9 (02:11:22:33:44:55) y todavía no se pudo identificar. Usa una dirección Wi-Fi privada (aleatoria), algo que los teléfonos y portátiles hacen por defecto. Puede ser Ana's iPhone volviendo a conectarse con una nueva dirección privada.");
    expect(tb("Tablet joined your network and is waiting for approval; it has no internet until you approve it."))
      .toBe("Tablet se conectó a tu red y está esperando aprobación; no tiene internet hasta que lo apruebes.");
  });

  it("translates threat, Wi-Fi and simulated alert descriptions", () => {
    expect(tb("192.168.1.5 contacted 203.0.113.9; AbuseIPDB confidence 90%.")).toBe("192.168.1.5 contactó con 203.0.113.9; confianza de AbuseIPDB: 90%.");
    expect(tb("Espressif smart device contacted 203.0.113.9; AbuseIPDB confidence 90%.")).toBe("Dispositivo inteligente Espressif contactó con 203.0.113.9; confianza de AbuseIPDB: 90%.");
    expect(tb("192.0.2.137 contacted 203.0.113.227; demo confidence 98%. (Simulated for demonstration -- no real threat-intel lookup was performed.)"))
      .toBe("192.0.2.137 contactó con 203.0.113.227; confianza de demo: 98%. (Simulado para la demostración: no se hizo ninguna consulta real de amenazas.)");
    expect(tb("Home Radar saw 34 Wi-Fi disconnect (deauthentication) frames aimed at many devices or broadcast to all of them in a short window (34 in all). This can be ordinary roaming or a router restarting its Wi-Fi, but a sustained burst can also mean something is trying to knock devices off the network. If devices keep dropping, restart the router and check that its Wi-Fi password and firmware are up to date. (Simulated for demonstration.)"))
      .toBe("Home Radar vio 34 órdenes de desconexión de Wi-Fi (desautenticación) dirigidas a muchos dispositivos o a todos a la vez en poco tiempo (34 en total). Puede ser algo normal, como dispositivos cambiando de punto de acceso o un router reiniciando su Wi-Fi, pero una ráfaga sostenida también puede significar que algo intenta expulsar dispositivos de la red. Si los dispositivos siguen desconectándose, reinicia el router y comprueba que la contraseña del Wi-Fi y el firmware estén al día. (Simulado para la demostración.)");
    expect(tb("laptop tried to reach bad.example, which is on a list of known malware, phishing or scam sites. Home Radar blocked it, so nothing was loaded. If this keeps happening, check that device for unwanted apps or browser extensions."))
      .toBe("laptop intentó entrar en bad.example, que está en una lista de sitios conocidos de malware, phishing o estafas. Home Radar lo bloqueó, así que no se cargó nada. Si sigue pasando, revisa ese dispositivo en busca de aplicaciones o extensiones del navegador no deseadas.");
    expect(tb("In the last hour this device recorded 420 internet lookups, about 6 times its usual 70. If you just switched it on or started using it, this is normal."))
      .toBe("En la última hora este dispositivo registró 420 consultas a internet, unas 6 veces lo habitual (70). Si acabas de encenderlo o de empezar a usarlo, es normal.");
  });

  it("translates habit explanations, including the \"vs.\" that is not a sentence break", () => {
    expect(tb("Living room camera sent 48 MB around 3 AM, when it is usually almost idle (about 12 KB), and contacted 4 websites it has never used before. Home Radar's habit model rated this hour 0.91 on a 0-1 unusualness scale (alerts start at 0.70)."))
      .toBe("Living room camera envió 48 MB sobre las 3 AM, cuando normalmente casi no hace nada (unos 12 KB) y contactó con 4 sitios web que nunca había usado. El modelo de hábitos de Home Radar puntuó esta hora con 0.91 en una escala de rareza de 0 a 1 (las alertas empiezan en 0.70).");
    expect(tb("Kids' tablet sent 12x more data than it usually does around noon (1.2 GB vs. about 100 MB). Home Radar's habit model rated this hour 0.75 on a 0-1 unusualness scale (alerts start at 0.70)."))
      .toBe("Kids' tablet envió 12 veces más datos de lo habitual sobre el mediodía (1.2 GB frente a unos 100 MB). El modelo de hábitos de Home Radar puntuó esta hora con 0.75 en una escala de rareza de 0 a 1 (las alertas empiezan en 0.70).");
    expect(tb("TV made 300 DNS requests around midnight, about 5x its usual 60.")).toBe("TV hizo 300 consultas DNS sobre la medianoche, unas 5 veces sus 60 habituales.");
    // A reason nobody has translated leaves the whole sentence alone rather than half of it.
    expect(tb("TV sent smoke signals around 3 AM.")).toBe("TV sent smoke signals around 3 AM.");
    expect(tb("Nothing out of the ordinary in the hour checked.")).toBe("Nada fuera de lo normal en la hora revisada.");
  });

  it("translates trust-score factors, their details and actions", () => {
    expect(tb("Starting point")).toBe("Punto de partida");
    expect(tb("Every device starts at full health; points come off only for specific, fixable problems."))
      .toBe("Todos los dispositivos empiezan con la puntuación máxima; solo se restan puntos por problemas concretos que se pueden arreglar.");
    expect(tb("Review this device and tap Trust if it is yours")).toBe("Revisa este dispositivo y pulsa Confiar si es tuyo");
    expect(tb("Blocked from known malware sites 1 time")).toBe("Bloqueado al intentar entrar en sitios de malware conocidos 1 vez");
    expect(tb("Blocked from known malware sites 4 times")).toBe("Bloqueado al intentar entrar en sitios de malware conocidos 4 veces");
    expect(tb("In the last 24 hours this device tried to reach known malicious sites 4 times; Home Radar stopped each attempt."))
      .toBe("En las últimas 24 horas este dispositivo intentó entrar en sitios maliciosos conocidos 4 veces; Home Radar detuvo cada intento.");
    expect(tb("Contacted flagged sites 2 times")).toBe("Contactó con sitios señalados como peligrosos 2 veces");
    expect(tb("Threat intelligence flagged 2 lookups from this device in the last 24 hours."))
      .toBe("Las listas de amenazas señalaron 2 consultas de este dispositivo en las últimas 24 horas.");
    expect(tb("This device contacted 180 different domains in 24 hours.")).toBe("Este dispositivo contactó con 180 dominios distintos en 24 horas.");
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
    expect(tb("New alert: New device connected")).toBe("Nueva alerta: Se conectó un dispositivo nuevo");
    expect(tb("\"Suspicious connection: 1.2.3.4\" was resolved.")).toBe("Se resolvió «Conexión sospechosa: 1.2.3.4».");
    expect(tb("Stopped 1 dangerous connection from Laptop")).toBe("Se detuvo 1 conexión peligrosa de Laptop");
    expect(tb("Stopped 5 dangerous connections")).toBe("Se detuvieron 5 conexiones peligrosas");
    expect(tb("Laptop's safety score dropped to 60")).toBe("La puntuación de seguridad de Laptop bajó a 60");
    expect(tb("It dropped from 100 to 94. Reason: Blocked from known malware sites 2 times: -6."))
      .toBe("Bajó de 100 a 94. Motivo: Bloqueado al intentar entrar en sitios de malware conocidos 2 veces: -6.");
    expect(tb("Laptop tried to reach a known-bad website 2 times this hour. Example: bad.example. It was blocked before it could cause harm."))
      .toBe("Laptop intentó entrar en un sitio web peligroso conocido 2 veces en esta hora. Ejemplo: bad.example. Se bloqueó antes de que pudiera causar daño.");
  });

  it("translates protection headlines", () => {
    expect(tb("All 4 of your devices are protected.")).toBe("Tus 4 dispositivos están protegidos.");
    expect(tb("None of your 4 devices are using Home Radar's protection yet.")).toBe("Ninguno de tus 4 dispositivos usa todavía la protección de Home Radar.");
    expect(tb("2 of your 4 devices are protected. The rest still need to be pointed at Home Radar."))
      .toBe("2 de tus 4 dispositivos están protegidos. El resto todavía tiene que apuntar a Home Radar.");
  });

  it("translates internet health headlines and outage summaries", () => {
    expect(tb("Your internet is working normally.")).toBe("Tu internet funciona con normalidad.");
    expect(tb("Your internet is down. Your router is fine, so your internet provider may have a problem."))
      .toBe("Tu internet está caído. Tu router está bien, así que puede que tu proveedor de internet tenga un problema.");
    expect(tb("Your internet was down for 1 hour 5 minutes at 3:07 PM")).toBe("Tu internet estuvo caído 1 hora 5 minutos a las 3:07 PM");
    expect(tb("Your internet has been down for less than a minute at 9:00 AM")).toBe("Tu internet lleva caído menos de un minuto a las 9:00 AM");
    expect(tb("Your internet was slow for 12 minutes starting at 8:15 AM")).toBe("Tu internet estuvo lento durante 12 minutos desde las 8:15 AM");
    expect(tb("Your internet was slow for 12 minutes at 8:15 AM")).toBe("Tu internet estuvo lento durante 12 minutos desde las 8:15 AM");
  });

  it("translates what the family changed (timeline details)", () => {
    expect(tb("Internet access was turned off for this device")).toBe("Se desactivó el acceso a internet de este dispositivo");
    expect(tb("Protection rules for this device were changed")).toBe("Se cambiaron las reglas de protección de este dispositivo");
    expect(tb("A quiet week: nothing needed your attention.")).toBe("Una semana tranquila: nada necesitó tu atención.");
  });

  it("translates the weekly summary", () => {
    expect(tb("3 dangerous connections stopped this week, and 1 new device joined."))
      .toBe("Esta semana se detuvieron 3 conexiones peligrosas y se unió 1 dispositivo nuevo.");
    expect(tb("This week: 5 new devices joined and 3 alerts raised.")).toBe("Esta semana: se unieron 5 dispositivos nuevos y hubo 3 alertas.");
    expect(tb("This week: 1 alert raised.")).toBe("Esta semana: hubo 1 alerta.");
    expect(tb("Home Radar stopped 4 dangerous connections. Most came from Kids' tablet."))
      .toBe("Home Radar detuvo 4 conexiones peligrosas. La mayoría vino de Kids' tablet.");
    // The listed names are devices' own names and stay as they are.
    expect(tb("5 new devices joined your network: 192.0.2.1, Espressif device, Wi-Fi router."))
      .toBe("Se unieron 5 dispositivos nuevos a tu red: 192.0.2.1, Espressif device, Wi-Fi router.");
    expect(tb("3 alerts raised, 3 still open.")).toBe("3 alertas, 3 siguen abiertas.");
    expect(tb("2 alerts raised, all handled.")).toBe("2 alertas, todas atendidas.");
    expect(tb("Protection settings were changed 1 time.")).toBe("Los ajustes de protección se cambiaron 1 vez.");
    expect(tb("Internet was paused 2 times.")).toBe("El internet se pausó 2 veces.");
    expect(tb("1,204 ad and tracking requests were blocked.")).toBe("Se bloquearon 1,204 solicitudes de anuncios y rastreo.");
  });

  it("translates the router checkup", () => {
    expect(tb("Your router looks fine: its admin page is protected and no apps have opened ports to the internet."))
      .toBe("Tu router se ve bien: su página de administración está protegida y ninguna app ha abierto puertos hacia internet.");
    expect(tb("Found 2 thing(s) to look at on your router.")).toBe("Cosas por revisar en tu router: 2.");
    expect(tb("Needs attention soon: Found 3 thing(s) to look at on your router, including 1 port(s) open to the internet."))
      .toBe("Requiere atención pronto. Cosas por revisar en tu router: 3. Puertos abiertos hacia internet: 1.");
    expect(tb("UPnP is turned on")).not.toBe("UPnP is turned on");
    expect(tb("Port 8080 is open to the internet for Garage camera")).toBe("El puerto 8080 está abierto hacia internet para Garage camera");
    expect(tb("Your router forwards TCP port 8080 from the internet to Garage camera (port 80). Anyone on the internet can try to reach that device."))
      .toBe("Tu router reenvía el puerto 8080 (TCP) desde internet hacia Garage camera (puerto 80). Cualquiera en internet puede intentar llegar a ese dispositivo.");
    const steps = "1. Open your router's admin page in a browser (often the address printed on the router's label).\n2. Sign in with your admin account.\n3. Look for 'Port Forwarding', 'Virtual Server' or 'UPnP' menus.\n4. Delete the entry for port 8080 if you do not recognise it.\n5. Turn UPnP off so it does not come back, then restart the device.";
    expect(tb(steps)).toMatch(/^1\. Abre la página de administración[\s\S]*\n4\. Elimina la entrada del puerto 8080 /);
    expect(tb(steps).split("\n")).toHaveLength(5);
    expect(tb("http://192.168.1.1/ answered; https://192.168.1.1/ did not")).toBe("http://192.168.1.1/ respondió; https://192.168.1.1/ no");
    expect(tb("page title: ARCHER AX50")).toBe("título de la página: ARCHER AX50");
    expect(tb("192.168.1.1 advertises an Internet Gateway Device")).toBe("192.168.1.1 se anuncia como puerta de enlace a internet (UPnP)");
  });

  it("translates the list of outside connections", () => {
    expect(tb("Home Radar can make 6 kinds of outside connection; 2 are switched on right now."))
      .toBe("Home Radar puede hacer 6 tipos de conexión externa. Activas en este momento: 2.");
    expect(tb("Ad and tracker blocklist (raw.githubusercontent.com)")).toBe("Lista de bloqueo de anuncios y rastreadores (raw.githubusercontent.com)");
    expect(tb("Upstream DNS server (1.1.1.1)")).toBe("Servidor DNS externo (1.1.1.1)");
    expect(tb("A normal empty web request. Nothing about your devices.")).toBe("Una solicitud web normal y vacía. Nada sobre tus dispositivos.");
    expect(tb("Weekly email digest")).not.toBe("Weekly email digest");
  });

  it("reads a list of names one known name at a time", () => {
    const device = (display_name, over = {}) => ({ custom_name: null, vendor_name: "Espressif", device_type: "iot_device", display_name, ...over });
    const devices = [device("Lamp, big", { custom_name: "Lamp, big" }), device("Espressif smart device"), device("Lamp", { custom_name: "Lamp" })];
    expect(tb("3 new devices joined your network: Lamp, big, Espressif smart device, Lamp.", devices))
      .toBe("Se unieron 3 dispositivos nuevos a tu red: Lamp, big, Dispositivo inteligente Espressif, Lamp.");
    expect(tb("1 new device joined your network: Someone else.", devices)).toBe("Se unió 1 dispositivo nuevo a tu red: Someone else.");
  });

  it("calls a kind of device what the rest of the app calls it", () => {
    const looks = (words) => tb(`Kitchen joined the network at 10.0.0.9 (aa:bb:cc:dd:ee:ff) and looks like ${words}.`);
    expect(looks("a smart device")).toMatch(/parece ser: dispositivo inteligente\.$/);
    expect(looks("an access point")).toMatch(/parece ser: punto de acceso\.$/);
    expect(looks("a camera")).toMatch(/parece ser: cámara\.$/);
    expect(looks("a TV")).toMatch(/parece ser: TV\.$/);
    // Every word the appliance has for a kind of device (TYPE_NOUNS in backend/insights/naming.py).
    const words = [...readFileSync("../backend/insights/naming.py", "utf8").match(/^TYPE_NOUNS = \{([\s\S]*?)^\}/m)[1].matchAll(/: "([^"]+)"/g)].map((m) => m[1]);
    expect(words.length).toBeGreaterThan(20);
    const same = new Set(["laptop", "router", "TV", "NAS"]); // Spanish says these the same way
    for (const word of words.filter((entry) => !same.has(entry))) expect(looks(`a ${word}`), word).not.toMatch(new RegExp(`: ${word}\\.$`));
  });

  it("translates the simulated malware alert", () => {
    expect(tb("Wi-Fi router tried to reach 203.0.113.22 3 times and was stopped each time; demo confidence 98%."))
      .toBe("Wi-Fi router intentó llegar a 203.0.113.22 3 veces y se detuvo cada intento; certeza de la demostración: 98%.");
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
