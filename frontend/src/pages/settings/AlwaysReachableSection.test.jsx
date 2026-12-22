import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../../api", () => ({ api: vi.fn() }));
import { api } from "../../api";
import { AlwaysReachableSection } from "./AlwaysReachableSection";
import { Family } from "../Family";
import { WebsiteCheck } from "../../components/WebsiteCheck";
import { ToastProvider } from "../../components/Toast";
import { translateBackend } from "../../lib/backendText";
import { setLanguage } from "../../lib/i18n";

const service = (over) => ({ name: "Nevada 211", phone: null, contact: null, spanish: null, domains: ["nevada211.org"], stopped_as_dangerous: [], ...over });
const LIST = {
  checked: "2026-12-22",
  removable: false,
  logged: false,
  groups: [
    { id: "crisis", label: "Crisis and suicide prevention", services: [
      service({ name: "988 Suicide & Crisis Lifeline", phone: "988", contact: "Call or text 988.", spanish: "Call 988 and press 2, or text AYUDA to 988.", domains: ["988lifeline.org", "linea988.org"] }),
    ] },
    { id: "sexual_assault", label: "Sexual assault", services: [service({ name: "National Sexual Assault Hotline (RAINN)", phone: "1-800-656-4673", domains: ["rainn.org"] })] },
  ],
};

beforeEach(() => { api.mockReset(); api.mockResolvedValue(LIST); setLanguage("en"); });
afterEach(() => setLanguage("en"));

describe("Always reachable, in Settings", () => {
  it("lists every group with how to reach it, its limits, and no way to remove anything", async () => {
    render(<AlwaysReachableSection />);
    await userEvent.click(await screen.findByText("See the full list"));
    const crisis = screen.getByRole("heading", { name: "Crisis and suicide prevention" }).closest("section");
    expect(within(crisis).getByText("Call or text 988.")).toBeVisible();
    expect(within(crisis).getByText(/In Spanish: Call 988 and press 2/)).toBeVisible();
    expect(within(crisis).getByText("988lifeline.org, linea988.org")).toBeVisible();
    expect(screen.getByText("Call 1-800-656-4673.")).toBeVisible();
    expect(screen.getByText(/checked every entry by hand on December 22, 2026/)).toBeVisible();
    expect(screen.getByText(/may not cover every service or chat window/)).toBeVisible();
    expect(screen.getByText(/browser's own history and at your internet provider/)).toBeVisible();
    expect(screen.getByText(/Mobile data works too/)).toBeVisible();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByText(/Blocked right now/)).toBeNull();
    expect(api).toHaveBeenCalledExactlyOnceWith("/dns/always-reachable");
  });

  it("says it all in Spanish", async () => {
    setLanguage("es");
    render(<AlwaysReachableSection />);
    await userEvent.click(await screen.findByText("Ver la lista completa"));
    expect(screen.getByRole("heading", { level: 2, name: "Siempre disponible" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Crisis y prevención del suicidio" })).toBeInTheDocument();
    expect(screen.getByText("988 Línea de Prevención del Suicidio y Crisis")).toBeVisible();
    expect(screen.getByText("En español: Llama al 988 y oprime 2, o envía AYUDA por mensaje de texto al 988.")).toBeVisible();
    expect(screen.getByText("Llama al 1-800-656-4673.")).toBeVisible();
    expect(screen.getByText(/22 de diciembre de 2026/)).toBeVisible();
    expect(document.body.textContent).not.toMatch(/\b(the|your|this|with|help)\b/i);
  });

  it("warns when the danger list stops an entry", async () => {
    api.mockResolvedValue({ ...LIST, groups: [{ ...LIST.groups[1], services: [service({ stopped_as_dangerous: ["rainn.org"] })] }] });
    render(<AlwaysReachableSection />);
    expect(await screen.findByText(/Blocked right now .*: rainn\.org\. The phone numbers still work\./)).toBeVisible();
  });

  it("keeps the explanation and offers another try when the list can't load", async () => {
    api.mockRejectedValueOnce(new Error("offline"));
    render(<AlwaysReachableSection />);
    expect(await screen.findByText("Couldn't load the list just now. The help on it still works.")).toBeVisible();
    expect(screen.getByText(/nobody can remove an entry/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("See the full list")).toBeVisible();
  });
});

describe("Always reachable, elsewhere", () => {
  it.each([
    ["en", "Crisis lines and Wi-Fi calling keep working during a pause or bedtime.", "See what is always reachable"],
    ["es", "Las líneas de crisis y las llamadas por Wi-Fi siguen funcionando durante una pausa o la hora de dormir.", "Ver qué está siempre disponible"],
  ])("the Family page says so and links to the list (%s)", async (language, line, link) => {
    setLanguage(language);
    api.mockResolvedValue([]);
    const onNavigate = vi.fn();
    render(<Family onNavigate={onNavigate} />);
    expect(await screen.findByText(line)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: link }));
    expect(onNavigate).toHaveBeenCalledExactlyOnceWith("Settings", "always-reachable");
  });

  it("Check a website explains why a help site is open", async () => {
    api.mockResolvedValue({ domain: "rainn.org", blocked: false, allowed_by: "always reachable" });
    render(<ToastProvider><WebsiteCheck initialDomain="rainn.org" autoCheck /></ToastProvider>);
    expect(await screen.findByText(/It is help that is always reachable/)).toBeVisible();
    expect(screen.queryByText(/always-allowed list/)).toBeNull();
  });

  it("a refused block rule is explained in Spanish", () => {
    setLanguage("es");
    expect(translateBackend("rainn.org is always reachable, so it can't be blocked.")).toBe("rainn.org siempre está disponible, así que no se puede bloquear.");
  });
});
