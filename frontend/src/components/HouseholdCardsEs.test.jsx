import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { setLanguage } from "../lib/i18n";

vi.mock("../api", () => ({ api: vi.fn(() => Promise.resolve({})) }));
import { BedtimeCard } from "./BedtimeCard";
import { SecurityChecksCard } from "./SecurityChecksCard";
import { HabitProfile } from "./HabitProfile";
import { bedtimeRange, clockLabel } from "./clock";
import { deviceCount } from "./counts";

afterEach(() => setLanguage("en"));

describe("household cards in Spanish", () => {
  it("formats clock times and counts by language", () => {
    expect(bedtimeRange("21:00", "07:00")).toBe("9:00\u00a0PM to 7:00\u00a0AM");
    expect(deviceCount(1)).toBe("1 device");
    setLanguage("es");
    expect(clockLabel("21:00")).toMatch(/^9:00\s*p\.\s*m\.$/);
    expect(clockLabel("25:00")).toBe("");
    expect(bedtimeRange("21:00", "07:00")).toMatch(/^de 9:00\s*p\.\s*m\. a 7:00\s*a\.\s*m\.$/);
    expect(deviceCount(1)).toBe("1 dispositivo");
    expect(deviceCount(3)).toBe("3 dispositivos");
  });

  it("translates the bedtime card", () => {
    setLanguage("es");
    const { unmount } = render(<BedtimeCard bedtime={{ devices: [] }} />);
    expect(screen.getByRole("heading", { name: "Hora de dormir" })).toBeTruthy();
    expect(screen.getByText(/Aún no hay horas de dormir/)).toBeTruthy();
    unmount();
    render(<BedtimeCard bedtime={{ devices: [{ device_id: 1, name: "Tablet", summary: "x", block_start: "21:00", block_end: "07:00", active_now: true }] }} />);
    expect(screen.getByText(/Todas las noches, de 9:00/)).toBeTruthy();
    expect(screen.getByText(/^Hora de dormir hasta las 7:00\s*a\.m\.$/)).toBeTruthy();
  });

  it("translates the security checks card", () => {
    setLanguage("es");
    render(<SecurityChecksCard vulnerabilities={{ status: "ok", devices: [], catalog_size: 5, catalog_is_sample: true }} />);
    expect(screen.getByRole("heading", { name: "Revisiones de seguridad" })).toBeTruthy();
    expect(screen.getByText(/Se revisaron 0\sdispositivos con una muestra de demostración de 5\sentradas/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Descargar el catálogo completo" })).toBeTruthy();
  });

  it("translates the habit chart labels", () => {
    setLanguage("es");
    render(<HabitProfile hours={[1, 2, 3]} highlightHour={21} />);
    expect(screen.getByRole("img").getAttribute("aria-label")).toMatch(/^Actividad típica por hora del día\. Este evento ocurrió a las 9\s*p\.\s*m\./);
  });
});
