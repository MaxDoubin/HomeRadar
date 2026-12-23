import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { setLanguage } from "./i18n";
import { serverText, tServer } from "./serverText";

beforeEach(() => setLanguage("es"));
afterEach(() => setLanguage("en"));

describe("serverText", () => {
  it("leaves everything alone in English", () => {
    setLanguage("en");
    expect(serverText("Maya's phone was approved")).toBe("Maya's phone was approved");
    expect(serverText("Your internet is working normally.")).toBe("Your internet is working normally.");
  });

  it("translates fixed sentences the appliance writes", () => {
    expect(serverText("Your internet is working normally.")).toBe("Tu internet funciona con normalidad.");
    expect(serverText("not configured")).toBe("sin configurar");
  });

  it("translates what CISA's catalog says about a maker", () => {
    expect(serverText("CISA lists no recent actively exploited router issues from TP-Link.")).toMatch(/^CISA no .*router.*TP-Link\.$/i);
    expect(serverText("Espressif makes network chips used inside many brands' products, so it doesn't identify this device's brand. Home Radar doesn't match it against the catalog.")).toMatch(/^Espressif fabrica/);
  });

  it("translates sentences with a name or a number inside, keeping the name as it is", () => {
    expect(serverText("Maya's phone joined your network")).toBe("Maya's phone se unió a tu red");
    expect(serverText("Blocked was blocked")).toBe("Se bloqueó: Blocked");
    expect(serverText("A device is waiting for approval")).toBe("Un dispositivo espera tu aprobación");
    expect(serverText("Stopped 3 dangerous connections from Smart TV")).toBe("Se detuvieron 3 conexiones peligrosas de Smart TV");
    expect(serverText("Stopped 1 dangerous connection")).toBe("Se detuvo 1 conexión peligrosa");
    expect(serverText("Smart TV tried to reach a known-bad website 4 times this hour. Example: bad.example. It was blocked before it could cause harm."))
      .toBe("Smart TV intentó entrar a un sitio web peligroso conocido 4 veces en esta hora. Ejemplo: bad.example. Se bloqueó antes de que pudiera causar daño.");
    expect(serverText("It dropped from 90 to 60. Reason: New open port found.")).toBe("Bajó de 90 a 60. Motivo: New open port found.");
    expect(serverText("Upstream DNS server (1.1.1.1)")).toBe("Servidor DNS externo (1.1.1.1)");
    expect(serverText("Home Radar can make 7 kinds of outside connection; 3 are switched on right now."))
      .toBe("Home Radar puede hacer 7 tipos de conexión externa. Activas en este momento: 3.");
  });

  it("translates an alert title nested inside a timeline sentence", () => {
    expect(serverText("New alert: New device connected")).toBe("Alerta nueva: Se conectó un dispositivo nuevo");
    expect(serverText("New alert: Suspicious connection: 203.0.113.9")).toBe("Alerta nueva: Conexión sospechosa: 203.0.113.9");
    expect(serverText("\"Many Wi-Fi disconnect frames seen\" was resolved.")).toBe("Se resolvió “Se detectaron muchos intentos de desconexión del Wi-Fi”.");
  });

  it("translates the durations inside outage sentences", () => {
    expect(serverText("Your internet was down for 1 hour 5 minutes at 3:05 PM")).toBe("Tu internet estuvo caído durante 1 hora 5 minutos, a las 3:05 PM");
    expect(serverText("Your internet was slow for less than a minute starting at 9:00 AM")).toBe("Tu internet estuvo lento durante menos de un minuto, desde las 9:00 AM");
    expect(serverText("Your internet has been down for 2 minutes at 9:00 AM")).toBe("Tu internet lleva 2 minutos caído, desde las 9:00 AM");
  });

  it("translates the router checkup, including multi-line steps", () => {
    expect(serverText("Needs attention soon: Found 2 thing(s) to look at on your router, including 1 port(s) open to the internet."))
      .toBe("Requiere atención pronto. Cosas por revisar en tu router: 2. Puertos abiertos hacia internet: 1.");
    expect(serverText("Port 8080 is open to the internet for Front door camera")).toBe("El puerto 8080 está abierto hacia internet para Front door camera");
    const steps = "1. Open your router's admin page in a browser (often the address printed on the router's label).\n2. Sign in with your admin account.\n3. Look for 'Port Forwarding', 'Virtual Server' or 'UPnP' menus.\n4. Delete the entry for port 8080 if you do not recognise it.\n5. Turn UPnP off so it does not come back, then restart the device.";
    expect(serverText(steps)).toContain("4. Elimina la entrada del puerto 8080 si no la reconoces.");
    expect(serverText(steps).split("\n")).toHaveLength(5);
  });

  it("shows a sentence it does not know exactly as the appliance wrote it", () => {
    expect(serverText("Something brand new happened to Maya's phone")).toBe("Something brand new happened to Maya's phone");
    expect(serverText("")).toBe("");
    expect(serverText(null)).toBe(null);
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
    expect(tServer("1 of your 12 devices are protected. The rest still need to be pointed at Home Radar.", { total: 12, covered: 1 }))
      .toBe("1 de tus 12 dispositivos están protegidos. Los demás todavía tienen que apuntar a Home Radar.");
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

  it("falls back to the server's own words when there is no entry", () => {
    setLanguage("es");
    expect(tServer("A brand new sentence about 192.168.1.50.", { address: "192.168.1.50" })).toBe("A brand new sentence about 192.168.1.50.");
    expect(tServer("", { address: "x" })).toBe("");
    expect(tServer(null)).toBe(null);
  });
});
