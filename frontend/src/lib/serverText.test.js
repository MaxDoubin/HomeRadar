import { afterEach, describe, expect, it } from "vitest";
import { setLanguage } from "./i18n";
import { tServer } from "./serverText";

afterEach(() => setLanguage("en"));

describe("tServer", () => {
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
