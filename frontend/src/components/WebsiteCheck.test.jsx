import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api", () => ({ api: vi.fn() }));
import { api } from "../api";
import { Traffic } from "../pages/Traffic";
import { blockReason } from "../lib/dnsApi";
import { setLanguage } from "../lib/i18n";
import { AllowButton, WebsiteCheck } from "./WebsiteCheck";

const devices = [{ id: 3, hostname: "Kids tablet" }, { id: 4, hostname: "Laptop" }];
const open = { domain: "games.example", device_id: null, blocked: false, category: null, reason: null, matched_rule: null, overridable: true, needs_confirm: false, allowed_by: null, blocked_on: [], protection_on: true, explanation: null };
let answers;
beforeEach(() => {
  api.mockReset();
  answers = { "": open };
  api.mockImplementation(async (path, options = {}) => {
    if (options.method === "POST") return { id: 1 };
    return answers[new URLSearchParams(path.split("?")[1]).get("device_id") || ""];
  });
});
afterEach(() => setLanguage("en"));
const asked = () => api.mock.calls.map(([path]) => path).filter((path) => path.startsWith("/dns/check"));
const type = () => userEvent.type(screen.getByRole("textbox"), "games.example{Enter}");

describe("Check a website for one device", () => {
  it("asks about the chosen device and says so", async () => {
    answers["3"] = { ...open, device_id: 3, blocked: true, category: "policy", reason: "custom device domain rule" };
    render(<Traffic traffic={{}} devices={devices} />);
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Check for" }), "Kids tablet");
    await type();
    expect(await screen.findByText("would be blocked on Kids tablet")).toBeInTheDocument();
    expect(screen.getByText("It's on the blocked websites list of this device.")).toBeInTheDocument();
    expect(asked()).toEqual(["/dns/check?domain=games.example&device_id=3&trace=1"]);
    // Allowing it goes to that device unless the person says otherwise.
    await userEvent.click(screen.getByRole("button", { name: "Allow this website" }));
    await waitFor(() => expect(api.mock.calls.some(([, o]) => o?.method === "POST")).toBe(true));
    expect(JSON.parse(api.mock.calls.find(([, o]) => o?.method === "POST")[1].body)).toMatchObject({ scope: "device", device_id: 3 });
  });

  it("clears an answer that was about another device", async () => {
    render(<WebsiteCheck devices={devices} />);
    await type();
    await screen.findByText("is not blocked");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Check for" }), "Laptop");
    expect(screen.queryByText("is not blocked")).toBeNull();
  });

  it("names the devices with their own rule instead of saying nothing blocks it", async () => {
    answers[""] = { ...open, blocked_on: [{ device_id: 3, name: "Kids tablet", all_websites: false }, { device_id: 4, name: "Laptop", all_websites: true }] };
    answers["3"] = { ...open, device_id: 3, blocked: true, category: "social" };
    render(<WebsiteCheck devices={devices} wasBlocked />);
    await type();
    expect(await screen.findByText("is blocked on some devices")).toBeInTheDocument();
    expect(screen.queryByText(/nothing in Home Radar/i)).toBeNull();
    expect(screen.getByText(/^Almost no website opens on these devices right now/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Laptop" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Kids tablet" }));
    expect(await screen.findByText("would be blocked on Kids tablet")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Check for" })).toHaveValue("3");
    expect(screen.getByText("would be blocked on Kids tablet")).toHaveFocus();
  });

  it("says an earlier block is gone only when every device was looked at", async () => {
    render(<WebsiteCheck devices={devices} wasBlocked />);
    await type();
    expect(await screen.findByText("It was blocked earlier, but nothing in Home Radar blocks it now.")).toBeInTheDocument();
    answers[""] = { ...open, blocked_on: undefined };
    await userEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByText(/^No household rule blocks it\. One device may still have its own rule/)).toBeInTheDocument();
    expect(screen.queryByText(/nothing in Home Radar blocks it now/)).toBeNull();
  });

  it("names the devices a block at home does not hold for", async () => {
    answers[""] = { ...open, blocked: true, category: "ads_trackers", open_on: [{ device_id: 4, name: "Laptop" }] };
    answers["4"] = { ...open, device_id: 4, allowed_by: "device allowlist", matched_rule: "games.example" };
    render(<WebsiteCheck devices={devices} />);
    await type();
    expect(await screen.findByText("would be blocked, but not on every device")).toBeInTheDocument();
    expect(screen.getByText(/^These devices are an exception/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Laptop" }));
    expect(await screen.findByText("is not blocked on Laptop")).toHaveFocus();
    expect(screen.getByText("It is on this device's always-allowed list.")).toBeInTheDocument();
    expect(screen.queryByText(/your always-allowed list/)).toBeNull();
  });

  it("names bedtime with its end", async () => {
    answers["3"] = { ...open, device_id: 3, blocked: true, category: "policy", bedtime_until: "07:00", explanation: null };
    render(<WebsiteCheck deviceId={3} />);
    await type();
    expect(await screen.findByText(/^It's bedtime on this device \(until 7:00\sAM\)\.$/)).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Check for" })).toBeNull(); // the device is given
  });
});

describe("A website that is only closed by a bedtime, a pause or a block", () => {
  const words = {
    en: {
      box: "Website to check", closed: "is closed on some devices right now", bad: /is not blocked|nothing in Home Radar/i,
      why: /^Almost no website opens on these devices right now, this one included\./, elsewhere: /^On any other device, Home Radar doesn't stop it\./,
      chosen: "would be blocked on Kids tablet", bedtime: /^It's bedtime on this device \(until 7:00\sAM\)\.$/, allow: "Allow this website",
      openInline: "Allow games.example", back: "Back to all devices",
      offHome: "Once it is on, this site would be blocked on some devices.", offWhy: /^Almost no website would open on these devices/,
      offOne: "Once it is on, this site would be blocked on Kids tablet.", offBad: "Once it is on, this site would open.",
    },
    es: {
      box: "Sitio web que revisar", closed: "no se abre en algunos dispositivos ahora mismo", bad: /no está bloqueado|Ninguna regla lo detiene|nada en Home Radar/i,
      why: /^En estos dispositivos casi ningún sitio web se abre ahora, y este tampoco\./, elsewhere: /^En cualquier otro dispositivo, Home Radar no lo bloquea\./,
      chosen: "sería bloqueado en Kids tablet", bedtime: /^Es hora de dormir en este dispositivo \(hasta 7:00\sa\.m\.\)\.$/, allow: "Permitir este sitio web",
      openInline: "Permitir games.example", back: "Volver a todos los dispositivos",
      offHome: "Al activarla, este sitio se bloquearía en algunos dispositivos.", offWhy: /^En estos dispositivos casi ningún sitio web se abriría ahora/,
      offOne: "Al activarla, este sitio se bloquearía en Kids tablet.", offBad: "Al activarla, este sitio se abriría.",
    },
  };
  const closedOn = [{ device_id: 3, name: "Kids tablet", all_websites: true }, { device_id: 4, name: "Laptop", all_websites: true }];
  const atBedtime = { ...open, device_id: 3, blocked: true, category: "policy", bedtime_until: "07:00" };

  describe.each(["en", "es"])("%s", (language) => {
    const w = words[language];
    beforeEach(() => { setLanguage(language); answers = { "": { ...open, blocked_on: closedOn }, 3: atBedtime }; });

    it.each([false, true])("says where it is closed and never that nothing blocks it (blocked before: %s)", async (wasBlocked) => {
      render(<WebsiteCheck devices={devices} wasBlocked={wasBlocked} />);
      await userEvent.type(screen.getByRole("textbox", { name: w.box }), "games.example{Enter}");
      const verdict = await screen.findByText(w.closed);
      expect(verdict).toHaveClass("blocked");
      expect(verdict).not.toHaveClass("ok");
      expect(screen.queryByText(w.bad)).toBeNull();
      expect(screen.getByText(w.why)).toBeInTheDocument();
      expect(screen.getByText(w.elsewhere)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Laptop" })).toBeInTheDocument();
    });

    it("opens the site for one closed device from the Allow button in the list", async () => {
      render(<AllowButton domain="games.example" devices={devices} />);
      await userEvent.click(screen.getByRole("button", { name: w.openInline }));
      expect(await screen.findByText(w.closed)).toBeInTheDocument();
      expect(screen.queryByText(w.bad)).toBeNull();
      await userEvent.click(screen.getByRole("button", { name: "Kids tablet" }));
      expect(await screen.findByText(w.chosen)).toHaveFocus();
      expect(screen.getByText(w.bedtime)).toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: w.back }));
      expect(await screen.findByText(w.closed)).toHaveFocus();
      expect(screen.queryByRole("button", { name: w.back })).toBeNull();
      await userEvent.click(screen.getByRole("button", { name: "Kids tablet" }));
      await userEvent.click(await screen.findByRole("button", { name: w.allow }));
      await waitFor(() => expect(api.mock.calls.some(([, o]) => o?.method === "POST")).toBe(true));
      expect(JSON.parse(api.mock.calls.find(([, o]) => o?.method === "POST")[1].body)).toMatchObject({ domain: "games.example", scope: "device", device_id: 3 });
    });

    it("gives a device without a name one in the language of the page", async () => {
      answers[""] = { ...open, blocked_on: [{ device_id: 9, name: "Unknown device", all_websites: true }] };
      const unnamed = language === "es" ? "Dispositivo desconocido" : "Unknown device";
      const { unmount } = render(<AllowButton domain="games.example" />); // no list of devices yet
      await userEvent.click(screen.getByRole("button", { name: w.openInline }));
      expect(await screen.findByRole("button", { name: unnamed })).toBeInTheDocument();
      unmount();
      render(<WebsiteCheck devices={[{ id: 9, display_name: "Unknown device" }]} />);
      expect(screen.getByRole("option", { name: unnamed })).toBeInTheDocument();
    });

    it("does not promise that it would open once protection is on", async () => {
      answers = { "": { ...open, blocked_on: closedOn, protection_on: false }, 3: { ...atBedtime, protection_on: false } };
      render(<AllowButton domain="games.example" devices={devices} />);
      await userEvent.click(screen.getByRole("button", { name: w.openInline }));
      expect(await screen.findByText(w.offHome)).toBeInTheDocument();
      expect(screen.getByText(w.offWhy)).toBeInTheDocument();
      expect(screen.queryByText(w.offBad)).toBeNull();
      expect(screen.queryByText(w.elsewhere)).toBeNull();
      await userEvent.click(screen.getByRole("button", { name: "Kids tablet" }));
      expect(await screen.findByText(w.offOne)).toBeInTheDocument();
    });
  });
});

describe("Why it is blocked, in Spanish", () => {
  it("does not end a bedtime with two full stops", () => {
    setLanguage("es");
    expect(blockReason({ category: "policy", bedtime_until: "07:00" })).toMatch(/^Es hora de dormir en este dispositivo \(hasta 7:00\sa\.m\.\)\.$/);
  });
  it.each([
    ["threat", /^Está en una lista de sitios conocidos de malware/],
    ["ads_trackers", /^Está en una lista de anuncios y rastreadores, por eso/],
    ["adult", /^Está en la lista de sitios para adultos, que elegiste/],
    ["gambling", /^Está en la lista de sitios de apuestas, que elegiste/],
    ["social", /^Está en la lista de redes sociales, que elegiste/],
    ["gaming", /^Está en la lista de sitios de videojuegos, que elegiste/],
    ["streaming", /^Está en la lista de sitios de transmisión de video, que elegiste/],
    ["policy", /^Está bloqueado por una regla del hogar, como/],
    ["bypass", /^Las apps pueden usarlo para saltarse Home Radar/],
    ["something_new", /^Está en una de las listas de bloqueo de Home Radar\.$/],
  ])("%s is one whole Spanish sentence", (category, sentence) => {
    setLanguage("es");
    expect(blockReason({ category })).toMatch(sentence);
    expect(blockReason({ category })).not.toMatch(/\b(the|list|websites|on)\b/);
  });
});
