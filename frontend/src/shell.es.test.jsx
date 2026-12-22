import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn(), dashboardSocket: vi.fn() }));
vi.mock("./api", () => ({
  api: mocks.api,
  dashboardSocket: mocks.dashboardSocket,
  setStoredToken: vi.fn(),
  reauthenticate: vi.fn(),
}));

import App from "./App";
import { deviceTypeLabel, explainAlert, formatClock, gradeVerdict, overviewHeadline, plural, reportTips } from "./insights";
import { setLanguage } from "./lib/i18n";
import { bedtimeWindow, friendlyError } from "./lib/format";
import { severityInfo, stateLabel } from "./lib/status";
import { timeAgo } from "./lib/time";

const dashboard = {
  status: { security_score: 88, open_alert_count: 1, device_count: 1, blocklist_domains: 50 },
  devices: [{ id: 1, hostname: "echo", device_type: "smart_speaker", is_authorized: 1, trust_score: 90, last_seen: new Date().toISOString() }],
  alerts: [{ id: 5, title: "New device joined the network", description: "x", severity: "warn", is_resolved: false, created_at: new Date().toISOString() }],
  traffic: { queries: 1, blocked: 0, timeline: [], top_domains: [] },
};

beforeEach(() => {
  setLanguage("es");
  mocks.dashboardSocket.mockImplementation(() => ({ close: vi.fn() }));
  mocks.api.mockImplementation((path) => {
    if (path === "/dashboard") return Promise.resolve(JSON.parse(JSON.stringify(dashboard)));
    if (path === "/setup") return Promise.resolve({ complete: true });
    if (path === "/scan") return Promise.resolve({ devices_found: 2 });
    return Promise.resolve({});
  });
});

afterEach(() => {
  setLanguage("en");
  vi.clearAllMocks();
});

describe("Spanish app shell", () => {
  it("translates navigation, top bar and the scan flow", async () => {
    const user = userEvent.setup();
    render(<App />);
    const nav = await screen.findByRole("navigation", { name: "Principal" });
    for (const label of ["Inicio", "Vista en vivo", "Dispositivos", "Alertas", "Privacidad", "Tráfico", "Configuración"]) {
      expect(within(nav).getByRole("button", { name: new RegExp(label) })).toBeInTheDocument();
    }
    expect(screen.getByRole("button", { name: "Boleta de seguridad" })).toBeInTheDocument();
    expect(document.title).toBe("Inicio · Home Radar");
    await user.click(screen.getByRole("button", { name: /Escanear ahora/ }));
    await waitFor(() => expect(screen.getAllByText(/Escaneo completo\. Se encontraron 2 dispositivos\./).length).toBeGreaterThan(0));
  });
});

describe("Spanish insights and helpers", () => {
  it("translates explanatory copy at call time", () => {
    expect(gradeVerdict("A")).toBe("La red de tu hogar está en excelente estado.");
    expect(explainAlert({ title: "Blocked DNS request" }).action).toMatch(/No tienes que hacer nada/);
    expect(deviceTypeLabel("iot_camera")).toBe("Cámara");
    expect(plural(2, "device")).toBe("2 dispositivos");
    expect(plural(1, "alert")).toBe("1 alerta");
    expect(overviewHeadline({ alerts: [{ severity: "warn" }], devices: [] }).text).toBe("Tu hogar está protegido. 1 alerta por revisar.");
    expect(reportTips({ devices: [{ is_authorized: 0 }] })[0]).toMatch(/^Revisa 1 dispositivo nuevo/);
    expect(formatClock("21:00")).toBe("9:00\u00a0p.\u00a0m.");
    expect(bedtimeWindow("21:00", "07:00")).toBe("de 9:00\u00a0p.\u00a0m. a 7:00\u00a0a.\u00a0m.");
    expect(friendlyError({ status: 0 })).toMatch(/No se puede conectar con Home Radar/);
    expect(severityInfo("critical").label).toBe("Amenaza");
    expect(stateLabel({ is_authorized: 1 }).label).toBe("De confianza");
    expect(timeAgo(new Date(Date.now() - 120000).toISOString())).toBe("hace 2 min");
    expect(timeAgo(null)).toBe("nunca");
  });

  it("returns to English when the language is reset", () => {
    setLanguage("en");
    expect(gradeVerdict("A")).toBe("Your home network is in great shape.");
    expect(timeAgo(null)).toBe("never");
  });
});

describe("Spanish document title", () => {
  it("updates the title when the language changes", async () => {
    const { act } = await import("@testing-library/react");
    render(<App />);
    await screen.findByRole("navigation", { name: "Principal" });
    expect(document.title).toBe("Inicio · Home Radar");
    act(() => setLanguage("en"));
    await waitFor(() => expect(document.title).toBe("Home · Home Radar"));
  });
});
