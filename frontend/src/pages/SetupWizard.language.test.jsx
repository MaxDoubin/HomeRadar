import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { setLanguage } from "../lib/i18n";

vi.mock("../api", () => ({ api: vi.fn(() => Promise.resolve({})) }));
import { api } from "../api";
import { SetupWizard } from "./SetupWizard";

afterEach(() => { cleanup(); setLanguage("en"); });

describe("SetupWizard language choice", () => {
  it("switches step 1 to Spanish when Español is picked", () => {
    setLanguage("en");
    render(<SetupWizard onComplete={() => {}} />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Turn this machine into your network lookout.");
    expect(screen.getByText("Prefer Spanish?")).toBeTruthy();
    expect(screen.getByText("¿Prefieres español?")).toBeTruthy();

    fireEvent.change(screen.getByLabelText(/Idioma/), { target: { value: "es" } });

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Convierte esta computadora en la vigilante de tu red.");
    expect(screen.getByText("Paso 1 de 3")).toBeTruthy();
    expect(screen.getByDisplayValue("Mi casa")).toBeTruthy();
    expect(document.documentElement.lang).toBe("es");
  });

  it("keeps a household name the family typed when the language changes", () => {
    setLanguage("en");
    render(<SetupWizard onComplete={() => {}} />);
    fireEvent.change(screen.getByDisplayValue("My Home"), { target: { value: "Casa Ruiz" } });
    fireEvent.change(screen.getByLabelText(/Idioma/), { target: { value: "es" } });
    expect(screen.getByDisplayValue("Casa Ruiz")).toBeTruthy();
  });

  it("sends the weekly email in the language the setup was read in", async () => {
    setLanguage("es");
    render(<SetupWizard onComplete={() => {}} />);
    for (let step = 0; step < 3; step += 1) fireEvent.click(screen.getAllByRole("button").at(-1));
    await vi.waitFor(() => expect(api.mock.calls.some(([path, options]) => path === "/setup" && JSON.parse(options.body).digest_language === "es")).toBe(true));
  });
});
