import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { setLanguage } from "./i18n";
import { translateBackend as tb } from "./backendText";

afterEach(() => setLanguage("en"));

describe("translateBackend in English", () => {
  it("returns backend text unchanged", () => {
    expect(tb("New device connected")).toBe("New device connected");
    expect(tb("All 4 of your devices are protected.")).toBe("All 4 of your devices are protected.");
  });
});

describe("translateBackend in Spanish", () => {
  beforeEach(() => setLanguage("es"));

  it("translates fixed alert titles", () => {
    expect(tb("New device connected")).toBe("Nuevo dispositivo conectado");
    expect(tb("New device waiting for approval")).toBe("Nuevo dispositivo esperando aprobación");
    expect(tb("Wi-Fi Deauthentication Attack Detected")).toBe("Se detectó un ataque de desautenticación Wi-Fi");
  });

  it("fills numbers and names into alert title patterns", () => {
    expect(tb("Home Radar found 12 devices on your network")).toBe("Home Radar encontró 12 dispositivos en tu red");
    expect(tb("Home Radar found 1 device on your network")).toBe("Home Radar encontró 1 dispositivo en tu red");
    expect(tb("Suspicious connection: 203.0.113.9")).toBe("Conexión sospechosa: 203.0.113.9");
    expect(tb("Blocked a dangerous website: bad.example")).toBe("Se bloqueó un sitio web peligroso: bad.example");
    expect(tb("Unusual activity from Living Room TV")).toBe("Actividad inusual de Living Room TV");
  });

  it("translates multi-sentence descriptions sentence by sentence, keeping unknown notes", () => {
    expect(tb("Home Radar found 3 devices on your network. Review the list and approve the ones you recognize; you will only be alerted about new devices from now on."))
      .toBe("Home Radar encontró 3 dispositivos en tu red. Revisa la lista y aprueba los que reconozcas; a partir de ahora solo recibirás avisos de dispositivos nuevos.");
    expect(tb("Detected 40 deauth frames from MAC aa:bb:cc:dd:ee:ff. This may be a Flipper Zero or similar tool attempting to disconnect devices."))
      .toBe("Se detectaron 40 tramas de desautenticación desde la MAC aa:bb:cc:dd:ee:ff. Puede ser un Flipper Zero o una herramienta parecida intentando desconectar dispositivos.");
    expect(tb("Kitchen Pi joined the network at 192.168.1.20 (aa:bb:cc:dd:ee:ff) and could not be identified yet. Some free note."))
      .toBe("Kitchen Pi se conectó a la red en 192.168.1.20 (aa:bb:cc:dd:ee:ff) y todavía no se pudo identificar. Some free note.");
    expect(tb("192.168.1.5 contacted 203.0.113.9; AbuseIPDB confidence 90%.")).toBe("192.168.1.5 contactó con 203.0.113.9; confianza de AbuseIPDB: 90%.");
  });

  it("translates timeline titles and details", () => {
    expect(tb("Ana's iPhone joined your network")).toBe("Ana's iPhone se conectó a tu red");
    expect(tb("A device was blocked")).toBe("Un dispositivo fue bloqueado");
    expect(tb("Printer is waiting for approval")).toBe("Printer está esperando aprobación");
    expect(tb("New alert: New device connected")).toBe("Nueva alerta: Nuevo dispositivo conectado");
    expect(tb("\"Suspicious connection: 1.2.3.4\" was resolved.")).toBe("Se resolvió «Conexión sospechosa: 1.2.3.4».");
    expect(tb("Stopped 1 dangerous connection from Laptop")).toBe("Se detuvo 1 conexión peligrosa de Laptop");
    expect(tb("Stopped 5 dangerous connections")).toBe("Se detuvieron 5 conexiones peligrosas");
    expect(tb("Laptop's safety score dropped to 60")).toBe("La puntuación de seguridad de Laptop bajó a 60");
    expect(tb("Laptop tried to reach a known-bad website 2 times this hour. Example: bad.example. It was blocked before it could cause harm."))
      .toBe("Laptop intentó entrar en un sitio web peligroso conocido 2 veces en esta hora. Ejemplo: bad.example. Se bloqueó antes de que pudiera causar daño.");
  });

  it("translates protection headlines", () => {
    expect(tb("All 4 of your devices are protected.")).toBe("Tus 4 dispositivos están protegidos.");
    expect(tb("None of your 4 devices are using Home Radar's protection yet.")).toBe("Ninguno de tus 4 dispositivos usa todavía la protección de Home Radar.");
    expect(tb("2 of your 4 devices are protected. The rest still need to be pointed at Home Radar."))
      .toBe("2 de tus 4 dispositivos están protegidos. El resto todavía tiene que apuntar a Home Radar.");
    expect(tb("1 of 3 devices is protected. 2 devices aren't protected yet.")).toBe("1 de 3 dispositivos está protegido. 2 dispositivos aún no están protegidos.");
  });

  it("translates internet health headlines and outage summaries", () => {
    expect(tb("Your internet is working normally.")).toBe("Tu internet funciona con normalidad.");
    expect(tb("Your internet is down. Your router is fine, so your internet provider may have a problem."))
      .toBe("Tu internet no funciona. Tu router está bien, así que tu proveedor de internet puede tener un problema.");
    expect(tb("Your internet was down for 1 hour 5 minutes at 3:07 PM")).toBe("Tu internet estuvo caído 1 hora 5 minutos a las 3:07 PM");
    expect(tb("Your internet has been down for less than a minute at 9:00 AM")).toBe("Tu internet lleva caído menos de un minuto a las 9:00 AM");
    expect(tb("Your internet was slow for 12 minutes starting at 8:15 AM")).toBe("Tu internet estuvo lento durante 12 minutos desde las 8:15 AM");
  });

  it("leaves unknown text and non-strings alone", () => {
    expect(tb("Something the backend invented today")).toBe("Something the backend invented today");
    expect(tb("")).toBe("");
    expect(tb(null)).toBe(null);
    expect(tb(undefined)).toBe(undefined);
  });
});
