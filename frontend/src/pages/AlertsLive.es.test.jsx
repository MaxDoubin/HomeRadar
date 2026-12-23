import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api", () => ({ api: vi.fn(() => Promise.resolve(null)) }));

import { setLanguage } from "../lib/i18n";
import { Alerts } from "./Alerts";
import LiveView, { nodeDescription } from "./LiveView";

const make = (id, over = {}) => ({ id, title: "New device joined the network", description: "An unrecognized device connected.", severity: "warn", device_id: 7, created_at: new Date(2026, 0, 1, 10, id).toISOString(), ...over });
const devices = [
  { id: 100, hostname: "router", device_type: "router", is_authorized: 1, ip: "192.168.1.1" },
  { id: 1, hostname: "tablet", device_type: "tablet", is_authorized: 0, ip: "192.168.1.20", first_seen: "2024-01-01T00:00:00Z" },
  { id: 2, hostname: "camera", device_type: "iot_camera", is_authorized: 2, ip: "192.168.1.21", first_seen: "2024-01-01T00:00:00Z" },
];

beforeEach(() => setLanguage("es"));
afterEach(() => setLanguage("en"));

describe("Alerts in Spanish", () => {
  it("translates the page, filters, group badges and confirmation", async () => {
    const user = userEvent.setup();
    render(<Alerts alerts={[make(1), make(2), make(3, { title: "Port scan detected", severity: "danger", device_id: 9 })]} onResolve={vi.fn()} onAlertAction={vi.fn()} />);
    expect(screen.getByRole("heading", { level: 1, name: "Alertas" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Filtrar alertas" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Amenazas/ })).toBeInTheDocument();
    // The filter counts alerts, so it is plural; the tag on one alert stays singular.
    expect(screen.getByRole("button", { name: "Simuladas 0" })).toBeInTheDocument();
    expect(screen.getByText("2 veces")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Mostrar las 2" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Resolver las 2" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Resolver todas las mostradas (3)" }));
    expect(screen.getByText("¿Resolver 3 alertas?")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sí, resolverlas todas" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancelar" })).toBeInTheDocument();
  });

  it("translates the alert itself and names its device as Devices does", () => {
    const device = { custom_name: null, vendor_name: "Espressif", device_type: "iot_device", display_name: "Espressif smart device" };
    render(<Alerts alerts={[make(1, { title: "Unusual activity from Espressif smart device", description: "Espressif smart device joined the network at 192.168.1.30 (24:0a:c4:00:00:01) and looks like a smart device (62% sure).", device })]} onResolve={vi.fn()} />);
    expect(screen.getByRole("heading", { level: 3, name: "Actividad inusual del dispositivo inteligente Espressif" })).toBeInTheDocument();
    expect(screen.getByText("Dispositivo inteligente Espressif se conectó a la red en 192.168.1.30 (24:0a:c4:00:00:01) y parece ser: dispositivo inteligente (62% de certeza).")).toBeInTheDocument();
  });

  it("shows the alert itself in Spanish, not only the page around it", () => {
    render(<Alerts alerts={[make(1, { title: "New device connected", description: "Laptop joined the network at 192.0.2.1 (02:FC:00:00:00:05) and could not be identified yet." })]} onResolve={vi.fn()} onAlertAction={vi.fn()} />);
    expect(screen.getByRole("heading", { name: "Se conectó un dispositivo nuevo" })).toBeInTheDocument();
    expect(screen.queryByText(/New device connected|joined the network|could not be/)).toBeNull();
    expect(screen.getByText(/Laptop/)).toBeInTheDocument();
  });

  it("translates the empty state", () => {
    render(<Alerts alerts={[]} onResolve={vi.fn()} onAlertAction={vi.fn()} />);
    expect(screen.getByText("Todo en orden")).toBeInTheDocument();
  });
});

describe("Live view in Spanish", () => {
  const renderLive = (props = {}) => render(<LiveView data={{ devices, alerts: [] }} event={null} story={{ running: false, step: 0 }} demoAvailable
    onRunScenario={() => {}} onPlayStory={() => {}} onAct={() => {}} onSelect={() => {}} {...props} />);

  it("translates the heading, scenario buttons, map and timeline", () => {
    renderLive();
    expect(screen.getByRole("heading", { level: 1, name: "Vista en vivo" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Reproducir historia de demostración/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Ataque al Wi-Fi/ })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Mapa de la red de tu casa" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "camera, bloqueado, Cámara, 192.168.1.21" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "tablet, por revisar, Tableta, 192.168.1.20" })).toBeInTheDocument();
    expect(screen.getByText(/Nada sospechoso últimamente/)).toBeInTheDocument();
  });

  it("describes a device in Spanish", () => {
    expect(nodeDescription(devices[1])).toMatch(/, por revisar, Tableta, 192\.168\.1\.20$/);
  });

  it("translates the investigation panel", () => {
    const device = { ...devices[1], vendor: "Acme" };
    renderLive({ event: { id: 1, kind: "new_device", device, alert: make(9) } });
    expect(screen.getByText("Investigando el dispositivo nuevo…")).toBeInTheDocument();
    expect(screen.getByText("Fabricante")).toBeInTheDocument();
  });

  it("translates the blocked-request panel as whole sentences", () => {
    renderLive({ event: { id: 2, kind: "malicious_dns", device: devices[1], alert: make(8, { title: "Blocked a dangerous website: evil.example", device_id: 1 }) } });
    expect(screen.getByRole("heading", { name: "Se bloqueó evil.example" })).toBeInTheDocument();
    expect(screen.getByText(/^tablet \(192\.168\.1\.20\) intentó abrir un sitio web que está en una lista de sitios peligrosos/)).toBeInTheDocument();
  });
});
