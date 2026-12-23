import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api", () => ({ api: vi.fn() }));
import { api } from "../api";
import { Traffic } from "../pages/Traffic";
import { blockReason } from "../lib/dnsApi";
import { setLanguage } from "../lib/i18n";
import { WebsiteCheck } from "./WebsiteCheck";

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
    expect(asked()).toEqual(["/dns/check?domain=games.example&device_id=3"]);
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
    expect(screen.getByText(/because of a bedtime, a pause or a block: Laptop\./)).toBeInTheDocument();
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

  it("names bedtime with its end", async () => {
    answers["3"] = { ...open, device_id: 3, blocked: true, category: "policy", bedtime_until: "07:00", explanation: null };
    render(<WebsiteCheck deviceId={3} />);
    await type();
    expect(await screen.findByText("It's bedtime on this device until 7:00 AM.")).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Check for" })).toBeNull(); // the device is given
  });
});

describe("Why it is blocked, in Spanish", () => {
  it("does not end a bedtime with two full stops", () => {
    setLanguage("es");
    expect(blockReason({ category: "policy", bedtime_until: "07:00" })).toMatch(/^Hasta las 7:00.+ es hora de dormir en este dispositivo\.$/);
  });
  it.each([
    ["threat", /^Está en una lista de sitios conocidos de malware/],
    ["ads_trackers", /^Está en una lista de anuncios y rastreadores, por eso/],
    ["adult", /^Está en la lista de sitios para adultos, que elegiste/],
    ["gambling", /^Está en la lista de sitios de apuestas, que elegiste/],
    ["social", /^Está en la lista de redes sociales, que elegiste/],
    ["gaming", /^Está en la lista de sitios de videojuegos, que elegiste/],
    ["streaming", /^Está en la lista de sitios de transmisión de video, que elegiste/],
    ["policy", /^Está en la lista de sitios bloqueados de este dispositivo\.$/],
    ["bypass", /^Las apps pueden usarlo para saltarse Home Radar/],
    ["something_new", /^Está en una de las listas de bloqueo de Home Radar\.$/],
  ])("%s is one whole Spanish sentence", (category, sentence) => {
    setLanguage("es");
    expect(blockReason({ category })).toMatch(sentence);
    expect(blockReason({ category })).not.toMatch(/\b(the|list|websites|on)\b/);
  });
});
