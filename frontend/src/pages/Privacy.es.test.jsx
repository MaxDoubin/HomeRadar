import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api, getStoredToken: () => "tok", tokenReady: async () => "tok" }));

import { setLanguage } from "../lib/i18n";
import { Privacy } from "./Privacy";

const report = {
  totals: { dns_queries: 200, tracker_requests: 40, companies: 1, blocked_requests: 12 },
  top_companies: [{ company: "Google", category: "Advertising", devices: 2, requests: 40, blocked: 12 }],
  devices: [{ device_id: 1, name: "Living room TV", device_type: "tv", tracker_requests: 40, dns_queries: 200, companies: [{ company: "Google" }] }],
};
const connections = { connections: [
  { id: "email", name: "Email digest", destination: null, purpose: "Weekly summary email.", enabled: false, last_used_at: null, data_sent: "The summary text.", how_to_disable: "Clear the SMTP host." },
], summary: { text: "" }, never_sent: ["Your browsing history"] };
const retention = { traffic_days: 30, alert_days: 180, health_days: 14, bounds: { traffic_days: { min: 1, max: 365 }, alert_days: { min: 7, max: 730 }, health_days: { min: 1, max: 90 } }, defaults: { traffic_days: 30, alert_days: 180, health_days: 14 } };

function mockApi(reportValue) {
  mocks.api.mockImplementation(async (path) => {
    if (path.startsWith("/privacy/report")) return reportValue;
    if (path === "/privacy/connections") return connections;
    if (path === "/privacy/retention") return retention;
    throw new Error(`unmocked ${path}`);
  });
}

beforeEach(() => { mocks.api.mockReset(); setLanguage("es"); });
afterEach(() => setLanguage("en"));

describe("Privacy in Spanish", () => {
  it("translates the tracker report", async () => {
    mockApi(report);
    render(<Privacy onNavigate={vi.fn()} />);
    expect(screen.getByRole("heading", { level: 1, name: "¿Quién te rastrea?" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Periodo" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Últimas 24 horas" })).toBeInTheDocument();
    expect(await screen.findByText("empresa detectada")).toBeInTheDocument();
    expect(screen.getByText("12 bloqueadas")).toBeInTheDocument();
    expect(screen.getByText("40 de 200 consultas (20%) fueron a rastreadores")).toBeInTheDocument();
    expect(screen.getByText(/Publicidad · 2\s+dispositivos/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ver todas las consultas de sitios web" })).toBeInTheDocument();
  });

  it("translates the Your data section", async () => {
    mockApi({ totals: {}, top_companies: [], devices: [] });
    render(<Privacy />);
    expect(await screen.findByRole("heading", { name: "Tus datos" })).toBeInTheDocument();
    expect(await screen.findByText("Aún no hay nada que contar")).toBeInTheDocument();
    expect(await screen.findByText("Home Radar nunca envía")).toBeInTheDocument();
    expect(await screen.findByLabelText("Consultas de sitios web")).toBeInTheDocument();
    expect(screen.getByText("Las alertas que ya atendiste se eliminan después de estos días. Las abiertas se quedan hasta que las resuelvas o caduquen. (de 7 a 730 días)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Usar los recomendados" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Descargar como JSON" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "¿Qué quieres eliminar?" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Revisar lo que se eliminará" })).toBeDisabled();
  });
});
