import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn(), getStoredToken: vi.fn(), setStoredToken: vi.fn() }));
vi.mock("../../api", () => ({ api: mocks.api, getStoredToken: mocks.getStoredToken, setStoredToken: mocks.setStoredToken }));

import { Settings } from "./Settings";
import { setLanguage, t } from "../../lib/i18n";
import { GLOSSARY } from "../../lib/glossary";
import esGlossary from "../../i18n/es/glossary";
import { validateRows, newRow } from "./customDns";

const settingsFixture = { household_name: "Test Home", digest_email: "", dns_upstream: "1.1.1.1", notifications_enabled: false, custom_dns_records: "{}" };

function impl(path, options = {}) {
  if (path === "/settings" && options.method === "PATCH") return Promise.resolve({ ...settingsFixture, ...JSON.parse(options.body) });
  if (path === "/settings") return Promise.resolve({ ...settingsFixture });
  if (path === "/health") return Promise.resolve({ status: "healthy", database: "ok", disk: { free_percent: 80 }, dns: { enabled: true }, warnings: [] });
  if (path === "/backups") return Promise.resolve({ backups: [{ name: "latest.db" }, { name: "old.db" }] });
  if (path === "/blocklists") return Promise.resolve({ domain_count: 10, sources: [] });
  return Promise.resolve({});
}

beforeEach(() => {
  mocks.api.mockReset();
  mocks.api.mockImplementation(impl);
  setLanguage("es");
});
afterEach(() => setLanguage("en"));

describe("Settings in Spanish", () => {
  it("shows the page, sections and buttons in Spanish", async () => {
    render(<Settings demoStory={{}} />);
    await screen.findByDisplayValue("Test Home");
    expect(screen.getByRole("heading", { level: 1, name: "Configuración" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Ir a una sección" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Hogar" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Teléfonos y tabletas" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Esta computadora" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Modo de presentación" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Correo semanal" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generar código de vinculación" })).toBeInTheDocument();
    expect(screen.getByText(/2 copias de seguridad/)).toBeInTheDocument();
    expect(screen.getByText(/Base de datos bien/)).toBeInTheDocument();
    expect(screen.getByText("Funciona con normalidad")).toBeInTheDocument();
  });

  it("translates InfoTip labels and definitions", async () => {
    const user = userEvent.setup();
    render(<Settings demoStory={{}} />);
    await screen.findByDisplayValue("Test Home");
    const button = screen.getAllByRole("button", { name: "¿Qué es DNS?" })[0];
    await user.click(button);
    expect(screen.getByText(esGlossary[GLOSSARY.dns.definition])).toBeVisible();
    expect(screen.getByText(/libreta de direcciones de Internet/)).toBeInTheDocument();
  });

  it("offers the email in Spanish to a new family, and the language in use to one that has it", async () => {
    const { unmount } = render(<Settings demoStory={{}} />);
    await screen.findByDisplayValue("Test Home");
    expect(screen.getByLabelText("Idioma del correo")).toHaveValue("es");
    unmount();
    mocks.api.mockImplementation((path, options) => (path === "/settings" ? Promise.resolve({ ...settingsFixture, digest_email: "mom@example.com", digest_language: "" }) : impl(path, options)));
    render(<Settings demoStory={{}} />);
    await screen.findByDisplayValue("mom@example.com");
    expect(screen.getByLabelText("Idioma del correo")).toHaveValue("en");
  });

  it("gives the server's reason for an unsent email in Spanish, with a next step", async () => {
    mocks.api.mockImplementation((path, options) => (path.startsWith("/digest/send") ? Promise.reject(new Error("Couldn't connect to 127.0.0.1:9")) : impl(path, options)));
    const user = userEvent.setup();
    render(<Settings demoStory={{}} />);
    await screen.findByDisplayValue("Test Home");
    await user.click(screen.getByRole("button", { name: "Enviar ahora" }));
    expect(await screen.findByText("No se pudo conectar con 127.0.0.1:9. Revisa la dirección y el puerto del servidor más abajo.")).toBeInTheDocument();
  });

  it("asks for confirmation in Spanish before signing out every phone", async () => {
    const user = userEvent.setup();
    render(<Settings demoStory={{}} />);
    await screen.findByDisplayValue("Test Home");
    await user.click(screen.getByRole("button", { name: "Cerrar sesión en todos los teléfonos" }));
    expect(screen.getByRole("group", { name: "Confirmar el cierre de sesión en todos los teléfonos" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sí, cerrar todas las sesiones" })).toBeInTheDocument();
  });

  it("shows validation errors and saved messages in Spanish", async () => {
    const { errors } = validateRows([newRow("", "bad")]);
    const [problems] = Object.values(errors);
    expect(problems.name).toBe("Escribe un nombre, como printer.lan.");
    expect(problems.ip).toContain("dirección IP");
    const user = userEvent.setup();
    render(<Settings demoStory={{}} />);
    await screen.findByDisplayValue("Test Home");
    await user.click(screen.getByRole("button", { name: "Guardar configuración" }));
    expect(await screen.findByText("Guardado.")).toBeInTheDocument();
  });

  it("has a Spanish entry for every glossary term and keeps English as the fallback", () => {
    for (const entry of Object.values(GLOSSARY)) {
      expect(esGlossary[entry.definition], entry.label).toBeTruthy();
      expect(esGlossary[entry.label], entry.label).toBeTruthy();
    }
    setLanguage("en");
    expect(t("Settings")).toBe("Settings");
  });
});
