import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api, getStoredToken: () => null, tokenReady: async () => "t" }));

import { setLanguage } from "../lib/i18n";
import { DeviceCoverageList, SelfTestResults } from "./Protection";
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

  it("leaves English unchanged", () => {
    setLanguage("en");
    expect(bannerMessage({ level: "partial", total_devices: 4, protected_devices: 3 })).toBe("3 of 4 devices are protected. 1 device isn't protected yet.");
  });
});
