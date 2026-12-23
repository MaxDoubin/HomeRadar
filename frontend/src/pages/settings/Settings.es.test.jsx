import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn(), getStoredToken: vi.fn(), setStoredToken: vi.fn() }));
vi.mock("../../api", () => ({ api: mocks.api, getStoredToken: mocks.getStoredToken, setStoredToken: mocks.setStoredToken }));

import { Settings } from "./Settings";
import { translateBackend } from "../../lib/backendText";
import { setLanguage, t } from "../../lib/i18n";
import { GLOSSARY } from "../../lib/glossary";
import esGlossary from "../../i18n/es/glossary";
import { validateRows, newRow } from "./customDns";
import { openLine } from "../../test/openLine";

const settingsFixture = { household_name: "Test Home", digest_email: "", dns_upstream: "1.1.1.1", notifications_enabled: false, custom_dns_records: "{}" };

function impl(path, options = {}) {
  if (path === "/settings" && options.method === "PATCH") return Promise.resolve({ ...settingsFixture, ...JSON.parse(options.body) });
  if (path === "/settings") return Promise.resolve({ ...settingsFixture });
  if (path === "/health") return Promise.resolve({ status: "healthy", database: "ok", disk: { free_percent: 80 }, dns: { enabled: true }, warnings: [] });
  if (path === "/backups") return Promise.resolve({ backups: [{ name: "latest.db" }, { name: "old.db" }] });
  if (path === "/dns/always-reachable") return Promise.resolve({ checked: "2026-12-22", groups: [] });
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
    await openLine("Avanzado");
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

  it("shows in Spanish, beside the name, why the appliance refused a name", async () => {
    const english = "988lifeline.org is always reachable, so it can't point somewhere else.";
    mocks.api.mockImplementation((path, options = {}) => (path === "/settings" && options.method === "PATCH"
      ? Promise.reject(Object.assign(new Error(translateBackend(english)), { fields: { custom_dns_records: translateBackend(english) } }))
      : impl(path, options)));
    const user = userEvent.setup();
    render(<Settings demoStory={{}} />);
    await screen.findByDisplayValue("Test Home");
    await openLine("Avanzado");
    await user.click(screen.getByRole("button", { name: "Agregar un nombre" }));
    const row = within(screen.getByRole("group", { name: "Nombre 1" }));
    const name = row.getByLabelText("Nombre");
    await user.type(name, "988Lifeline.org"); // phones like to start with a capital
    await user.type(row.getByLabelText("Dirección IP"), "192.168.1.10");
    await user.click(screen.getByRole("button", { name: "Guardar configuración de DNS" }));
    const spanish = "988lifeline.org siempre está disponible, así que no puede apuntar a otro lugar.";
    expect(await screen.findAllByText(spanish)).toHaveLength(1);
    expect(name).toBeInvalid();
    expect(name).toHaveAccessibleDescription(spanish);
    expect(document.body).not.toHaveTextContent("always reachable");
    // Correcting the name takes the message away.
    await user.type(name, "x");
    expect(screen.queryByText(spanish)).toBeNull();
    expect(name).toBeValid();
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
