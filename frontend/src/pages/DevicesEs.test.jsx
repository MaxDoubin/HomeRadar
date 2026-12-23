import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { setLanguage } from "../lib/i18n";

vi.mock("../api", () => ({
  api: vi.fn((path) => {
    if (path.includes("/trust")) return Promise.resolve({ reasons: ["Known maker"] });
    if (path.includes("/habits")) return Promise.resolve({ status: "learning", samples: 5, samples_needed: 48 });
    if (path.includes("/policy")) return Promise.resolve({ internet_enabled: true, blocked_domains: [], block_start: "21:00", block_end: "07:00" });
    if (path.includes("/traffic?")) return Promise.resolve([{ id: 1, domain: "example.com", was_blocked: 1 }]);
    if (path.includes("/findings")) return Promise.resolve([]);
    if (path.includes("/vulnerabilities")) return Promise.resolve({ status: "error" });
    if (path.includes("/privacy")) return Promise.resolve({ tracker_requests: 2, dns_queries: 10, companies: [] });
    if (path === "/bedtime") return Promise.resolve({ devices: [] });
    return Promise.resolve({ buckets: [] });
  }),
}));
import { Devices } from "./Devices";
import { DeviceDrawer } from "./DeviceDrawer";

const device = { id: 1, hostname: "kids-tablet", vendor: "", ip: "192.168.1.10", mac: "AA:BB:CC:00:11:22", device_type: "tablet", is_authorized: 0, trust_score: 40, fingerprint_confidence: 0.5, last_seen: new Date().toISOString(), first_seen: new Date().toISOString() };

afterEach(() => setLanguage("en"));

describe("Devices in Spanish", () => {
  it("translates the list", () => {
    setLanguage("es");
    render(<Devices devices={[device]} onSelect={() => {}} onScan={() => {}} busy={false} />);
    expect(screen.getByRole("heading", { name: "Dispositivos" })).toBeTruthy();
    expect(screen.getByText(/dispositivo en tu red, 1 por revisar\./)).toBeTruthy();
    expect(screen.getByRole("button", { name: /Escanear la red/ })).toBeTruthy();
    expect(screen.getByLabelText("Buscar dispositivos")).toBeTruthy();
    expect(screen.getAllByText("Por revisar").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Bloqueados 0" })).toBeTruthy();
  });

  it("translates the drawer", async () => {
    setLanguage("es");
    render(<DeviceDrawer device={device} onClose={() => {}} onUpdate={() => {}} />);
    expect(screen.getByRole("button", { name: "Confiar en este dispositivo" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Bloquear este dispositivo" })).toBeTruthy();
    expect(screen.getAllByTitle("Puntuación de confianza 40 / 100").length).toBeTruthy();
    expect(screen.getByText("50% de certeza")).toBeTruthy();
    expect(await screen.findByText("Hora de dormir")).toBeTruthy();
    await waitFor(() => expect(screen.getByText(/Aún está aprendiendo: 5 de 48 horas/)).toBeTruthy());
    expect(screen.getByText("Bloqueado")).toBeTruthy();
    expect(await screen.findByText(/Todas las noches, de .* a /)).toBeTruthy();
  });
});
