import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../../api", () => ({ api: vi.fn() }));
import { api } from "../../api";
import { AlwaysReachableSection } from "./AlwaysReachableSection";
import { Family } from "../Family";
import { WebsiteCheck } from "../../components/WebsiteCheck";
import { ToastProvider } from "../../components/Toast";
import { translateBackend } from "../../lib/backendText";
import { setLanguage } from "../../lib/i18n";

const service = (over) => ({ name: "Nevada 211", phone: null, contact: null, spanish: null, texts: false, note: null, chat: [], domains: ["nevada211.org"], stopped_as_dangerous: [], ...over });
const LIFELINE = service({ name: "988 Suicide & Crisis Lifeline", phone: "988", contact: "Call or text 988.", spanish: "Call 988 and press 2, or text AYUDA to 988.", texts: true, chat: ["challenges.cloudflare.com"], domains: ["988lifeline.org", "linea988.org"] });
const MISSING_KIDS = service({ name: "National Center for Missing & Exploited Children", phone: "1-800-843-5678", spanish: "Call 1-800-843-5678. The report form is in Spanish too.", domains: ["missingkids.org"] });
const RUNAWAY = service({ name: "National Runaway Safeline", phone: "1-800-786-2929", contact: "Call or text 1-800-786-2929.", texts: true, domains: ["1800runaway.org"] });
const listOf = (...groups) => ({ checked: "2026-12-22", removable: false, logged: false, groups: groups.map(([id, label, ...services]) => ({ id, label, services })) });
const LIST = listOf(
  ["crisis", "Crisis and suicide prevention", LIFELINE],
  ["missing", "Runaway, missing and exploited children", MISSING_KIDS, RUNAWAY],
  ["emergency", "Emergency information", service({ name: "911.gov, how to use 911", phone: "911", contact: "In an emergency, call 911.", note: "This website only explains how 911 works.", domains: ["911.gov"] })],
);
const entry = (name) => screen.getByText(name).closest("li");
const linesOf = (name) => [...entry(name).children].slice(1).map((line) => line.textContent);

beforeEach(() => { api.mockReset(); api.mockResolvedValue(LIST); setLanguage("en"); });
afterEach(() => setLanguage("en"));

describe("Always reachable, in Settings", () => {
  it("lists every group with how to reach it, its limits, and no way to remove anything", async () => {
    render(<AlwaysReachableSection />);
    await userEvent.click(await screen.findByText("See the full list"));
    const crisis = screen.getByRole("heading", { name: "Crisis and suicide prevention" }).closest("section");
    expect(within(crisis).getByText("988lifeline.org, linea988.org")).toBeVisible();
    expect(linesOf("988 Suicide & Crisis Lifeline")).toEqual([
      "Call or text 988.",
      "In Spanish: Call 988 and press 2, or text AYUDA to 988.",
      "988lifeline.org, linea988.org",
      "Also needed by its chat: challenges.cloudflare.com",
    ]);
    expect(linesOf("National Center for Missing & Exploited Children")[0]).toBe("Call 1-800-843-5678.");
    expect(linesOf("911.gov, how to use 911").slice(0, 2)).toEqual(["This website only explains how 911 works.", "In an emergency, call 911."]);
    expect(screen.getByText(/checked every entry by hand on December 22, 2026/)).toBeVisible();
    expect(screen.getByText(/may not cover every service or chat window/)).toBeVisible();
    expect(screen.getByText(/browser's own history and at your internet provider/)).toBeVisible();
    expect(screen.getByText(/Mobile data works too/)).toBeVisible();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByText(/blocked right now/)).toBeNull();
    expect(api).toHaveBeenCalledExactlyOnceWith("/dns/always-reachable");
  });

  it("makes every number that can be called a link, and none that is only for texting", async () => {
    api.mockResolvedValue(listOf(["crisis", "Crisis and suicide prevention", LIFELINE,
      service({ name: "Crisis Text Line", contact: "Text HOME to 741741." }),
      service({ name: "Nevada 211", phone: "211", contact: "Call 211 or 1-866-535-5654, or text your ZIP code to 898211. Monday to Friday, 9 AM to 9 PM." })]));
    render(<AlwaysReachableSection />);
    await userEvent.click(await screen.findByText("See the full list"));
    const links = (name) => within(entry(name)).queryAllByRole("link").map((link) => [link.textContent, link.getAttribute("href")]);
    expect(links("Crisis Text Line")).toEqual([]);
    expect(links("Nevada 211")).toEqual([["211", "tel:211"], ["1-866-535-5654", "tel:+18665355654"]]);
    expect(links("988 Suicide & Crisis Lifeline")).toEqual([["988", "tel:988"], ["988", "tel:988"]]); // one per sentence
  });

  it("puts the Spanish way first for Spanish readers, and says where none could be confirmed", async () => {
    setLanguage("es");
    render(<AlwaysReachableSection />);
    await userEvent.click(await screen.findByText("Ver la lista completa"));
    expect(screen.getByRole("heading", { level: 2, name: "Siempre disponible" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Crisis y prevención del suicidio" })).toBeInTheDocument();
    expect(linesOf("988 Línea de Prevención del Suicidio y Crisis").slice(0, 2)).toEqual([
      "Llama al 988 y oprime 2, o envía AYUDA por mensaje de texto al 988.",
      "En inglés: Llama o envía un mensaje de texto al 988.",
    ]);
    expect(linesOf(/Centro Nacional para Menores/).slice(0, -1)).toEqual(["Llama al 1-800-843-5678. El formulario de denuncia también está en español."]);
    expect(linesOf(/National Runaway Safeline/).slice(0, 2)).toEqual([
      "Llama o envía un mensaje de texto al 1-800-786-2929.",
      "No pudimos confirmar atención en español.",
    ]);
    // Nobody should hesitate to call 911 because of their language.
    expect(entry("911.gov, cómo usar el 911")).not.toHaveTextContent("No pudimos confirmar");
    expect(screen.getByText(/22 de diciembre de 2026/)).toBeVisible();
    expect(document.body.textContent).not.toMatch(/\b(the|your|this|with|help)\b/i);
  });

  it("warns when the danger list stops an entry, at the top and beside the entry", async () => {
    const onNavigate = vi.fn();
    api.mockResolvedValue(listOf(["crisis", "Crisis and suicide prevention",
      { ...LIFELINE, stopped_as_dangerous: ["chat.988lifeline.org"] },
      service({ name: "Crisis Text Line", texts: true, contact: "Text HOME to 741741.", stopped_as_dangerous: ["crisistextline.org"] }),
      { ...MISSING_KIDS, stopped_as_dangerous: ["missingkids.org", "ncmec.org"] }, RUNAWAY]));
    render(<AlwaysReachableSection onNavigate={onNavigate} />);
    expect(await screen.findByText("These help sites are blocked right now: chat.988lifeline.org, crisistextline.org, missingkids.org, ncmec.org. They are on the list of known malware and phishing sites. The phone numbers still work.")).toBeVisible();
    await userEvent.click(screen.getByText("See the full list"));
    expect(linesOf("988 Suicide & Crisis Lifeline")[0]).toBe("chat.988lifeline.org is blocked right now. Call or text instead.");
    expect(linesOf("Crisis Text Line")[0]).toBe("crisistextline.org is blocked right now. Text instead.");
    expect(linesOf("National Center for Missing & Exploited Children")[0]).toBe("missingkids.org, ncmec.org are blocked right now. Call instead.");
    expect(entry("National Runaway Safeline")).not.toHaveTextContent("blocked");
    await userEvent.click(screen.getByRole("button", { name: "Check a website" }));
    expect(onNavigate).toHaveBeenCalledExactlyOnceWith("Protection", "website-check");
  });

  it("speaks of one site when there is one, in Spanish too", async () => {
    setLanguage("es");
    api.mockResolvedValue(listOf(["crisis", "Crisis and suicide prevention", { ...LIFELINE, stopped_as_dangerous: ["988lifeline.org"] }]));
    render(<AlwaysReachableSection />);
    expect(await screen.findByText(/^Este sitio de ayuda está bloqueado ahora: 988lifeline\.org\. Está en la lista/)).toBeVisible();
    await userEvent.click(screen.getByText("Ver la lista completa"));
    expect(linesOf("988 Línea de Prevención del Suicidio y Crisis")[0]).toBe("988lifeline.org está bloqueado ahora. Llama o envía un mensaje de texto.");
  });

  it("keeps the explanation and the keyboard's place while the list is tried again", async () => {
    let answer;
    api.mockRejectedValueOnce(new Error("offline"));
    api.mockRejectedValueOnce(new Error("still offline"));
    api.mockImplementationOnce(() => new Promise((resolve) => { answer = resolve; }));
    render(<AlwaysReachableSection />);
    const failure = "Couldn't load the list just now. The help on it still works.";
    expect(await screen.findByText(failure)).toBeVisible();
    expect(screen.getByText(/nobody can remove an entry/)).toBeVisible();
    const user = userEvent.setup();
    const button = screen.getByRole("button", { name: "Try again" });
    button.focus();
    await user.keyboard("{Enter}");
    expect(await screen.findByText(failure)).toBeVisible();
    expect(button).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("status")).toHaveTextContent("Loading the list…");
    expect(button).toHaveFocus();
    await user.keyboard("{Enter}"); // pressing it twice asks once
    expect(api).toHaveBeenCalledTimes(3);
    await act(async () => answer(LIST));
    expect(screen.getByText("See the full list")).toHaveFocus();
  });

  it("does not take the focus when the list simply loads", async () => {
    render(<AlwaysReachableSection />);
    expect(await screen.findByText("See the full list")).not.toHaveFocus();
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
    expect(await screen.findByText("This is always reachable, even during a pause or bedtime. Home Radar does not write visits down, but the browser's own history can still show them.")).toBeVisible();
    expect(screen.queryByText(/always-allowed list/)).toBeNull();
  });

  it.each([
    ["en", "Phones use this name to test your Wi-Fi. It keeps working during a pause or bedtime, so that the phone doesn't take your Wi-Fi for broken and switch to mobile data. Everything else stays closed."],
    ["es", "Los teléfonos usan este nombre para probar tu Wi-Fi. Sigue funcionando durante una pausa o la hora de dormir, para que el teléfono no crea que tu Wi-Fi falla y se pase a los datos móviles. Todo lo demás sigue cerrado."],
  ])("Check a website explains why a phone's Wi-Fi test is open (%s)", async (language, line) => {
    setLanguage(language);
    api.mockResolvedValue({ domain: "captive.apple.com", blocked: false, allowed_by: "connection test" });
    render(<ToastProvider><WebsiteCheck initialDomain="captive.apple.com" autoCheck /></ToastProvider>);
    expect(await screen.findByText(line)).toBeVisible();
  });

  it("a refused block rule is explained in Spanish", () => {
    setLanguage("es");
    expect(translateBackend("rainn.org is always reachable, so it can't be blocked. Nothing was saved. Remove it, then save again."))
      .toBe("rainn.org siempre está disponible, así que no se puede bloquear. No se guardó nada. Quítalo y guarda de nuevo.");
  });
});
