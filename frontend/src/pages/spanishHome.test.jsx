import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";

let week = null;
vi.mock("../api", () => ({
  api: vi.fn((path) => {
    if (path === "/settings") return Promise.resolve({ household_name: "" });
    if (path === "/timeline/weekly-summary" && week) return Promise.resolve(week);
    return Promise.reject(new Error("offline"));
  }),
}));

import { setLanguage } from "../lib/i18n";
import { Overview } from "./Overview";
import { ReportCard } from "./ReportCard";
import { SetupWizard } from "./SetupWizard";
import { ActivityChart } from "../components/ActivityChart";
import { BedtimeCard } from "../components/BedtimeCard";
import { openLine } from "../test/openLine";

const data = {
  status: { security_score: 92, device_count: 2, open_alert_count: 1 },
  devices: [
    { id: 1, ip: "192.168.1.5", hostname: "Laptop", device_type: "laptop", is_authorized: 1 },
    { id: 2, ip: "192.168.1.6", hostname: "Cam", device_type: "camera", is_authorized: 0 },
  ],
  alerts: [{ id: 9, title: "New device joined", severity: "info", created_at: new Date().toISOString() }],
  traffic: { queries: 40, blocked: 3, timeline: [{ queries: 4, blocked: 1 }] },
};

describe("Spanish: Home, report card and setup", () => {
  beforeEach(() => setLanguage("es"));
  afterEach(() => setLanguage("en"));

  it("translates the Home page", async () => {
    render(<Overview data={data} onNavigate={() => {}} onSelect={() => {}} onOpenReport={() => {}} />);
    expect(screen.getByText("Calificación de seguridad")).toBeInTheDocument();
    expect(screen.getByText("Revisar 1 alerta")).toBeInTheDocument();
    expect(screen.getByText("Abrir el mapa en vivo")).toBeInTheDocument();
    expect(screen.getByText("Necesita tu atención")).toBeInTheDocument();
    expect(screen.getByText("Dispositivos en tu red")).toBeInTheDocument();
    expect(screen.getByText("consultas bloqueadas hoy")).toBeInTheDocument();
    // Requests are "bloqueadas"; a blocked device elsewhere is "bloqueado".
    expect(document.querySelector(".figure")).toHaveTextContent(/consultas · \d+ bloqueadas$/);
    expect(screen.getByText("Bloqueadas")).toBeInTheDocument();
    expect(screen.getByText("Ver boleta de seguridad")).toBeInTheDocument();
    expect(screen.getByLabelText("Solicitudes por hora, con las solicitudes bloqueadas resaltadas")).toBeInTheDocument();
    expect(await openLine("Esta semana y en total")).toHaveTextContent("Resumen de la semana, totales, horas de dormir y revisiones de seguridad");
  });

  it("translates what the server wrote on Home: alerts, the week and bedtimes", async () => {
    week = { headline: "2 lookups of dangerous websites stopped this week, and 1 new device joined.", highlights: ["You blocked 1 device."], counts: {} };
    render(<Overview data={{ ...data, alerts: [{ ...data.alerts[0], title: "New device connected" }] }} onNavigate={() => {}} onSelect={() => {}} onOpenReport={() => {}} />);
    expect(screen.getByText("Se conectó un dispositivo nuevo")).toBeInTheDocument();
    await openLine("Esta semana y en total");
    expect(await screen.findByText("Esta semana se detuvieron 2 consultas de sitios web peligrosos y se conectó 1 dispositivo nuevo.")).toBeInTheDocument();
    expect(screen.getByText("Bloqueaste 1 dispositivo.")).toBeInTheDocument();
    week = null;
    render(<BedtimeCard bedtime={{ devices: [
      { device_id: 1, name: "Tablet", summary: "Bedtime until 7:00 AM", block_start: "21:00", block_end: "07:00", active_now: true, internet_enabled: true },
      { device_id: 2, name: "Console", summary: "Internet paused", block_start: "21:00", block_end: "07:00", active_now: true, internet_enabled: false }] }} />);
    expect(screen.getByText(/^Hora de dormir hasta las 7:00/)).toBeInTheDocument();
    expect(screen.getByText("Internet en pausa hasta que lo reanudes")).toBeInTheDocument();
  });

  it("translates the loading and unreachable states and the empty chart", () => {
    const { rerender } = render(<Overview data={{}} loadState="loading" />);
    expect(screen.getByText("Revisando tu casa…")).toBeInTheDocument();
    rerender(<Overview data={{}} loadState="unreachable" onRetry={() => {}} />);
    expect(screen.getByRole("button", { name: "Intentar de nuevo" })).toBeInTheDocument();
    rerender(<ActivityChart timeline={[]} />);
    expect(screen.getByText(/Aún no hay actividad de DNS/)).toBeInTheDocument();
  });

  it("translates the report card and formats the date in Spanish", async () => {
    render(<ReportCard data={data} onClose={() => {}} />);
    await waitFor(() => expect(screen.getByText("Tu hogar")).toBeInTheDocument());
    expect(screen.getByText("Boleta de seguridad del hogar")).toBeInTheDocument();
    expect(screen.getByText("Imprimir / Guardar como PDF")).toBeInTheDocument();
    expect(screen.getAllByText("Por revisar").length).toBeGreaterThan(0);
    expect(screen.getByText("Lo que va bien")).toBeInTheDocument();
    expect(screen.getByText("Tus próximos 3 pasos")).toBeInTheDocument();
    expect(screen.getByText(/^Preparada el .* de \d{4}$/)).toBeInTheDocument();
    expect(screen.getByText(/^Tu puntaje de seguridad es 92 de 100, una calificación de /)).toBeInTheDocument();
  });

  it("translates the setup wizard", () => {
    render(<SetupWizard onComplete={() => {}} />);
    expect(screen.getByText("Paso 1 de 3")).toBeInTheDocument();
    expect(screen.getByText("Convierte esta computadora en la vigilante de tu red.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continuar" })).toBeInTheDocument();
    expect(screen.getByDisplayValue("Mi casa")).toBeInTheDocument();
  });
});
