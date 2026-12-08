import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api, getStoredToken: () => null, tokenReady: async () => "t" }));

import { setLanguage } from "../lib/i18n";
import { DeviceCoverageList, Protection, SelfTestResults } from "./Protection";
import { DnsSetupGuide } from "../components/DnsSetupGuide";
import { ProtectionBanner, bannerMessage } from "../components/ProtectionBanner";

const setup = {
  lan_ip: "192.168.1.5", recommended_dns: "192.168.1.5", port_note: null,
  router_steps: ["Open your router page."], os_steps: { windows: ["Open Settings."] }, isp_notes: [],
};

beforeEach(() => setLanguage("es"));
afterEach(() => setLanguage("en"));

describe("Protection in Spanish", () => {
  it("translates the banner message and button", () => {
    expect(bannerMessage({ level: "off" })).toBe("La protección está desactivada, así que Home Radar no está bloqueando nada.");
    expect(bannerMessage({ level: "partial", total_devices: 4, protected_devices: 2 })).toBe("2 de 4 dispositivos están protegidos. 2 dispositivos aún no están protegidos.");
    expect(bannerMessage({ level: "partial", total_devices: 2, protected_devices: 1 })).toBe("1 de 2 dispositivos está protegido. 1 dispositivo aún no está protegido.");
    render(<ProtectionBanner status={{ level: "unprotected", total_devices: 0, protected_devices: 0 }} />);
    expect(screen.getByLabelText("Estado de la protección")).toBeInTheDocument();
    expect(screen.getByText("Home Radar aún no está protegiendo tus dispositivos.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Terminar la configuración" })).toBeInTheDocument();
  });

  it("translates coverage pills and self-test results", () => {
    render(<>
      <DeviceCoverageList devices={[{ device_id: 1, name: "Phone", ip: "", coverage: "covered", last_query_at: null }, { device_id: 2, name: "TV", ip: "", coverage: "not_covered", last_query_at: null }]} />
      <SelfTestResults result={{ ok: false, summary: "s", allowed_test: { name: "a", passed: true }, blocked_test: { name: "b", passed: false } }} />
    </>);
    expect(screen.getByText("Protegido")).toBeInTheDocument();
    expect(screen.getByText("Aún no")).toBeInTheDocument();
    expect(screen.getAllByText("aún no se han visto consultas de sitios web")).toHaveLength(2);
    expect(screen.getByText("Pasó")).toBeInTheDocument();
    expect(screen.getByText("No pasó")).toBeInTheDocument();
  });

  it("translates the DNS setup guide", () => {
    render(<DnsSetupGuide setup={setup} />);
    expect(screen.getByRole("heading", { name: "Configura la protección" })).toBeInTheDocument();
    expect(screen.getByText("Escribe esto como servidor DNS:")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copiar dirección" })).toBeInTheDocument();
    expect(screen.getByRole("tablist", { name: "Elige un tipo de dispositivo" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Consolas de videojuegos" })).toBeInTheDocument();
  });

  it("translates the sentences the appliance writes: headline, self-test and setup steps", async () => {
    const steps = {
      ...setup, recommended_dns: "192.168.1.5",
      router_steps: ["Set the primary DNS server to 192.168.1.5. Leave the second DNS box empty, because a second server lets devices skip Home Radar."],
      os_steps: { windows: ["Enter 192.168.1.5 as the Preferred DNS and save."] },
    };
    render(<>
      <SelfTestResults result={{ ok: true, summary: "Filtering works: normal sites load and known bad sites are blocked.", allowed_test: { name: "example.com", passed: true, detail: "A normal website looked up fine." }, blocked_test: { name: "bad.example", passed: true, detail: "A known bad website was blocked." } }} />
      <DnsSetupGuide setup={steps} />
    </>);
    expect(screen.getByText("El filtrado funciona: los sitios normales cargan y los sitios peligrosos conocidos se bloquean.")).toBeInTheDocument();
    expect(screen.getByText("Un sitio web normal se consultó sin problemas.")).toBeInTheDocument();
    expect(screen.getByText("Se bloqueó un sitio web peligroso conocido.")).toBeInTheDocument();
    expect(screen.getByText(/^Pon 192\.168\.1\.5 como servidor DNS primario\./)).toBeInTheDocument();
    expect(screen.getByText("Escribe 192.168.1.5 como DNS preferido y guarda.")).toBeInTheDocument();

    mocks.api.mockImplementation((path) => Promise.resolve(path === "/protection/status"
      ? { level: "partial", headline: "2 of your 5 devices are protected. The rest still need to be pointed at Home Radar.", total_devices: 5, protected_devices: 2, devices: [], dns: { listening: true, answering: true } }
      : steps));
    render(<Protection />);
    expect(await screen.findByText("2 de tus 5 dispositivos están protegidos. Los demás todavía tienen que apuntar a Home Radar.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Algunos dispositivos aún no están protegidos" })).toBeInTheDocument();
  });

  it("leaves English unchanged", () => {
    setLanguage("en");
    expect(bannerMessage({ level: "partial", total_devices: 4, protected_devices: 3 })).toBe("3 of 4 devices are protected. 1 device isn't protected yet.");
  });
});
