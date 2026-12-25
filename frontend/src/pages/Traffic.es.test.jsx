import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

vi.mock("../api", () => ({ api: vi.fn(() => Promise.resolve(null)) }));

import { setLanguage, t } from "../lib/i18n";
import { ToastProvider } from "../components/Toast";
import { Traffic } from "./Traffic";
import { ProtectionSection } from "./settings/ProtectionSection";
import { openLine } from "../test/openLine";

afterEach(() => setLanguage("en"));

describe("Website lookups in Spanish", () => {
  beforeEach(() => setLanguage("es"));

  it("counts lookups, not every connection the traffic monitor saw", () => {
    render(<ToastProvider><Traffic traffic={{ queries: 40, lookups: 31, blocked: 3, timeline: [], top_domains: [] }} /></ToastProvider>);
    expect(screen.getByText("31")).toBeInTheDocument();
    expect(screen.queryByText("40")).toBeNull();
  });

  it("translates the heading, summary, panels and empty state", () => {
    render(<ToastProvider><Traffic traffic={{ queries: 12, blocked: 3, timeline: [], top_domains: [] }} /></ToastProvider>);
    expect(screen.getByRole("heading", { level: 1, name: "Consultas de sitios web" })).toBeInTheDocument();
    expect(screen.getByText("Qué sitios web consultan tus dispositivos y qué detuvo Home Radar.")).toBeInTheDocument();
    expect(screen.getByLabelText("Resumen de consultas")).toBeInTheDocument();
    expect(screen.getByText("consultas en las últimas 24 horas")).toBeInTheDocument();
    expect(screen.getByText("amenazas y rastreadores bloqueados")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Solicitudes por hora" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Los más consultados" })).toBeInTheDocument();
    expect(screen.getByText("Esto se llena cuando los dispositivos usan Home Radar para sus consultas de internet.")).toBeInTheDocument();
  });

  it("translates the Protection settings group", async () => {
    render(<ToastProvider><ProtectionSection blocklists={{ domain_count: 1500, sources: ["a", "b"] }} setBlocklists={vi.fn()} settings={{}} setSettings={vi.fn()} /></ToastProvider>);
    expect(screen.getByRole("heading", { level: 2, name: "Protección" })).toBeInTheDocument();
    expect(screen.getByText("Qué bloquea Home Radar y de qué servicios externos depende.")).toBeInTheDocument();
    expect(screen.getByText(/^1.?500 sitios web conocidos de malware, phishing y rastreo en las listas, de 2\sfuentes\. Se bloquean en los dispositivos que usan Home Radar\.$/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Actualizar ahora" })).toBeInTheDocument();
    await openLine("Avanzado");
    expect(screen.getByRole("button", { name: "Buscar" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Actualizar lista" })).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Busca una marca, un producto o un CVE")).toBeInTheDocument();
    expect(await screen.findByText("Búsqueda segura en buscadores")).toBeInTheDocument();
  });
});

describe("Traffic strings in English", () => {
  it("keeps the English text unchanged", () => {
    setLanguage("en");
    expect(t("{count} known malware, phishing and tracking websites on the lists, from {sources}. They are blocked on devices that use Home Radar.", { count: "1,500", sources: "2 sources" })).toBe("1,500 known malware, phishing and tracking websites on the lists, from 2 sources. They are blocked on devices that use Home Radar.");
    expect(t("Updated: {count} known vulnerabilities on file.", { count: "12" })).toBe("Updated: 12 known vulnerabilities on file.");
  });
});
