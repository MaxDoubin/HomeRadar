import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api", () => ({ api: vi.fn() }));
import { api } from "../api";
import { WebsiteCheck } from "./WebsiteCheck";
import { DeviceProtection, AllowedWebsites } from "./DeviceProtection";
import { SafeSearchSettings, BypassSettings } from "../pages/settings/ProtectionControls";
import { Traffic } from "../pages/Traffic";
import es from "../i18n/es/protection-controls";
import { setLanguage } from "../lib/i18n";

const err = (status, message) => Object.assign(new Error(message), { status });
const blockedAds = { domain: "ads.example.com", blocked: true, category: "ads_trackers", reason: "x", matched_rule: "ads.example.com", overridable: true, needs_confirm: false };
const threat = { ...blockedAds, domain: "evil.test", category: "threat", needs_confirm: true };
let routes;
afterEach(() => setLanguage("en"));
beforeEach(() => {
  api.mockReset();
  routes = {};
  api.mockImplementation(async (path, options = {}) => {
    const key = `${options.method || "GET"} ${path.split("?")[0]}`;
    const handler = routes[key];
    if (!handler) throw err(404, "Not Found");
    return typeof handler === "function" ? handler(path, options) : handler;
  });
});
const calls = (key) => api.mock.calls.filter(([p, o]) => `${o?.method || "GET"} ${p.split("?")[0]}` === key);

describe("WebsiteCheck", () => {
  it("rejects bad input without calling the API", async () => {
    render(<WebsiteCheck />);
    await userEvent.type(screen.getByLabelText("Website to check"), "not a domain");
    await userEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(screen.getByText(/doesn't look like a website address/)).toBeInTheDocument();
    expect(api).not.toHaveBeenCalled();
  });
  it("explains a block and allows it for the household", async () => {
    routes["GET /dns/check"] = blockedAds;
    routes["GET /devices"] = [{ id: 3, hostname: "kid-tablet" }];
    routes["POST /dns/allow"] = { id: 1 };
    render(<WebsiteCheck />);
    await userEvent.type(screen.getByLabelText("Website to check"), "ads.example.com");
    await userEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByText("would be blocked")).toBeInTheDocument();
    expect(screen.getByText("It's on a list of ads and trackers, so Home Radar blocks it.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Allow this website" }));
    await waitFor(() => expect(calls("POST /dns/allow")).toHaveLength(1));
    expect(JSON.parse(calls("POST /dns/allow")[0][1].body)).toMatchObject({ domain: "ads.example.com", scope: "household", confirm_threat: false });
    expect(await screen.findByText(/Allowed\. It may take a moment/)).toBeInTheDocument();
  });
  it("requires an explicit confirmation step for threat sites", async () => {
    routes["GET /dns/check"] = threat;
    routes["GET /devices"] = [];
    routes["POST /dns/allow"] = { id: 2 };
    render(<WebsiteCheck />);
    await userEvent.type(screen.getByLabelText("Website to check"), "evil.test");
    await userEvent.click(screen.getByRole("button", { name: "Check" }));
    await userEvent.click(await screen.findByRole("button", { name: "Allow this website" }));
    expect(calls("POST /dns/allow")).toHaveLength(0);
    expect(screen.getByText(/Careful: this site may be dangerous/)).toBeInTheDocument();
    const confirm = screen.getByRole("button", { name: "Allow anyway" });
    expect(confirm).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(confirm);
    await waitFor(() => expect(JSON.parse(calls("POST /dns/allow")[0][1].body).confirm_threat).toBe(true));
  });
  const check = async (result, language = "en") => {
    setLanguage(language);
    routes["GET /dns/check"] = result;
    routes["GET /devices"] = [];
    render(<WebsiteCheck />);
    await userEvent.type(screen.getByRole("textbox"), result.domain);
    await userEvent.click(screen.getByRole("button", { name: language === "es" ? "Revisar" : "Check" }));
    await screen.findByText(result.domain);
  };
  it("says when nothing is really being blocked, because protection is off", async () => {
    await check({ ...blockedAds, protection_on: false });
    expect(screen.getByText(/^Protection isn't running, so nothing is being blocked right now\./)).toBeInTheDocument();
  });
  it("puts the protection note first, with the way there, and says what would happen after that", async () => {
    const onNavigate = vi.fn();
    routes["GET /dns/check"] = { ...blockedAds, domain: "fine.example", blocked: false, category: null, reason: null, matched_rule: null, protection_on: false, blocked_on: [] };
    render(<WebsiteCheck devices={[]} onNavigate={onNavigate} />);
    await userEvent.type(screen.getByRole("textbox"), "fine.example{Enter}");
    expect(await screen.findByText("Once it is on, this site would open.")).toBeInTheDocument();
    // Neither a verdict nor advice about the site: nothing was filtering in the first place.
    expect(screen.queryByText(/is not blocked|problem is probably the website/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "See Protection" }));
    expect(onNavigate).toHaveBeenCalledWith("Protection");
    cleanup();
    await check({ ...blockedAds, protection_on: false });
    expect(screen.getByText("Once it is on, this site would be blocked.")).toBeInTheDocument();
    expect(screen.queryByText("would be blocked")).toBeNull();
  });
  it("leads on from where it stands when it is the card on the Protection page", async () => {
    const onSetUp = vi.fn();
    const ask = async (props, answer) => {
      cleanup();
      routes["GET /dns/check"] = { ...blockedAds, decided_by: { scope: "home" }, ...answer };
      render(<WebsiteCheck here devices={[]} onNavigate={() => {}} {...props} />);
      await userEvent.type(screen.getByRole("textbox"), "ads.example{Enter}");
      expect(await screen.findByText("You can change this under “What to block”, further down on this page.")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "See Protection" })).toBeNull();
    };
    await ask({ onSetUp }, { protection_on: false });
    await userEvent.click(screen.getByRole("button", { name: "Go to the setup steps" }));
    expect(onSetUp).toHaveBeenCalledTimes(1);
    // Without an answer about protection there are no steps on the page to go to.
    await ask({}, { protection_on: false });
    expect(screen.queryByRole("button", { name: "Go to the setup steps" })).toBeNull();
  });
  it("stays quiet about protection while it is running, and with an older answer", async () => {
    await check({ ...blockedAds, protection_on: true });
    expect(screen.queryByText(/Protection isn't running/)).toBeNull();
    cleanup();
    await check(blockedAds);
    expect(screen.queryByText(/Protection isn't running/)).toBeNull();
  });
  it("names the address a forwarding site leads to, and explains in Spanish", async () => {
    await check({ ...threat, domain: "shop.example", redirects_to: "evil.example", overridable: false,
      explanation: "This website sends visitors on to an address on the dangerous list, so allowing it won't help." }, "es");
    expect(screen.getByText("Envía a quienes lo visitan a evil.example, y esa dirección es la que se bloquea.")).toBeInTheDocument();
    expect(screen.queryByText(/This website sends visitors/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Permitir este sitio web" })).toBeNull();
  });
  it("says a search page opens in its safe version", async () => {
    await check({ ...blockedAds, domain: "google.com", blocked: false, category: null, reason: null, safe_version: "safesearch" });
    expect(screen.getByText("It opens with safe search on.")).toBeInTheDocument();
  });
  it("offers no allow button when the block can't be overridden", async () => {
    routes["GET /dns/check"] = { ...blockedAds, overridable: false, explanation: "This device is paused." };
    render(<WebsiteCheck />);
    await userEvent.type(screen.getByLabelText("Website to check"), "a.com");
    await userEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByText("This device is paused.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Allow this website" })).toBeNull();
  });
  it("hides itself when the endpoint is missing", async () => {
    render(<WebsiteCheck />);
    await userEvent.type(screen.getByLabelText("Website to check"), "a.com");
    await userEvent.click(screen.getByRole("button", { name: "Check" }));
    await waitFor(() => expect(screen.queryByLabelText("Website to check")).toBeNull());
  });
});

describe("Website lookups", () => {
  it("shows Allow only beside blocked domains and checks first", async () => {
    routes["GET /dns/check"] = blockedAds;
    routes["GET /devices"] = [];
    render(<Traffic traffic={{ top_domains: [{ domain: "ads.example.com", count: 5, blocked: 5 }, { domain: "fine.com", count: 9, blocked: 0 }], timeline: [] }} />);
    expect(screen.getAllByRole("button", { name: /^Allow / })).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Allow ads.example.com" }));
    expect(await screen.findByText("would be blocked")).toBeInTheDocument();
    expect(calls("GET /dns/check")[0][0]).toContain("domain=ads.example.com");
  });
});

describe("Settings controls", () => {
  it("saves safe search and YouTube level, and shows errors", async () => {
    routes["GET /dns/safesearch"] = { enabled: false, youtube_restricted: "off", devices: [] };
    routes["PUT /dns/safesearch"] = (p, o) => ({ enabled: false, youtube_restricted: "off", devices: [], ...JSON.parse(o.body) });
    render(<SafeSearchSettings />);
    const box = await screen.findByRole("checkbox", { name: /Safe search for search engines/ });
    await waitFor(() => expect(box).not.toBeDisabled());
    await userEvent.click(box);
    await waitFor(() => expect(box).toBeChecked());
    await userEvent.click(screen.getByRole("radio", { name: /Strict/ }));
    await waitFor(() => expect(screen.getByRole("radio", { name: /Strict/ })).toBeChecked());
    routes["PUT /dns/safesearch"] = () => { throw err(500, "Boom"); };
    await userEvent.click(screen.getByRole("radio", { name: /Moderate/ }));
    expect(await screen.findByText("Boom")).toBeInTheDocument();
  });
  it("renders nothing when safe search or bypass endpoints are missing", async () => {
    const { container } = render(<><SafeSearchSettings /><BypassSettings /></>);
    await waitFor(() => expect(api).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
  it("toggles bypass protections with honest explanations", async () => {
    routes["GET /dns/bypass"] = { block_canaries: false, block_public_doh: false, detect_encrypted_dns: true, devices_detected: [{ device_id: 1, name: "iPad" }] };
    routes["PUT /dns/bypass"] = (p, o) => ({ block_canaries: false, block_public_doh: true, detect_encrypted_dns: true, devices_detected: [], ...JSON.parse(o.body) });
    render(<BypassSettings />);
    expect(await screen.findByText(/VPNs that use those services may stop working/)).toBeInTheDocument();
    expect(await screen.findByText("iPad")).toBeInTheDocument();
    const box = screen.getByRole("checkbox", { name: /Block outside private DNS services/ });
    await userEvent.click(box);
    await waitFor(() => expect(JSON.parse(calls("PUT /dns/bypass")[0][1].body)).toEqual({ block_public_doh: true }));
    await waitFor(() => expect(box).toBeChecked());
  });
});

describe("AllowedWebsites", () => {
  const entry = { id: 1, domain: "good.com", scope: "household", device_id: null, remaining_seconds: null, threat_confirmed: false };
  it("lists, validates, adds and removes", async () => {
    let list = { household: [entry], devices: [] };
    routes["GET /dns/allow"] = () => list;
    routes["POST /dns/allow"] = (p, o) => { list = { household: [...list.household, { ...entry, id: 2, domain: JSON.parse(o.body).domain }], devices: [] }; return {}; };
    routes["DELETE /dns/allow/good.com"] = () => { list = { household: list.household.filter((e) => e.domain !== "good.com"), devices: [] }; return { removed: true }; };
    render(<AllowedWebsites />);
    expect(await screen.findByText("good.com")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Website to always allow"), "nope");
    await userEvent.click(screen.getByRole("button", { name: "Always allow" }));
    expect(await screen.findByText(/doesn't look like a website address/)).toBeInTheDocument();
    await userEvent.clear(screen.getByLabelText("Website to always allow"));
    await userEvent.type(screen.getByLabelText("Website to always allow"), "new.org");
    await userEvent.selectOptions(screen.getByLabelText("For how long"), "60");
    await userEvent.click(screen.getByRole("button", { name: "Always allow" }));
    expect(await screen.findByText("new.org")).toBeInTheDocument();
    expect(JSON.parse(calls("POST /dns/allow")[0][1].body)).toMatchObject({ scope: "household", minutes: 60 });
    await userEvent.click(screen.getByRole("button", { name: "Remove good.com" }));
    await waitFor(() => expect(screen.queryByText("good.com")).toBeNull());
  });
});

describe("A website on the list that turned out to be dangerous", () => {
  it.each([["en", /check it under “Check a website” on the Protection page/], ["es", /revísalo en “Revisar un sitio web”, en la página Protección/]])("leads to a page that exists (%s)", async (language, words) => {
    routes["GET /dns/allow"] = { household: [{ id: 1, domain: "bad.example", scope: "household", device_id: null, remaining_seconds: null, blocked_as_dangerous: true }], devices: [] };
    setLanguage(language);
    try {
      render(<AllowedWebsites />);
      expect(await screen.findByText(words)).toBeInTheDocument();
    } finally { setLanguage("en"); }
  });
});

describe("DeviceProtection", () => {
  it("saves a per-device override and lists only that device's allowed sites", async () => {
    routes["GET /dns/safesearch"] = { enabled: true, youtube_restricted: "moderate", devices: [] };
    routes["PUT /devices/7/dns/safesearch"] = (p, o) => ({ device_id: 7, safesearch: null, youtube_restricted: null, ...JSON.parse(o.body) });
    routes["DELETE /devices/7/dns/safesearch"] = { device_id: 7 };
    routes["GET /dns/allow"] = { household: [], devices: [{ id: 5, domain: "mine.com", scope: "device", device_id: 7, remaining_seconds: 7200 }, { id: 6, domain: "other.com", scope: "device", device_id: 8, remaining_seconds: null }] };
    render(<DeviceProtection deviceId={7} />);
    expect(await screen.findByText("mine.com")).toBeInTheDocument();
    expect(screen.queryByText("other.com")).toBeNull();
    expect(screen.getByText("2 hours left")).toBeInTheDocument();
    const select = screen.getByRole("combobox", { name: /YouTube Restricted Mode/ });
    await waitFor(() => expect(select).not.toBeDisabled());
    await userEvent.selectOptions(select, "strict");
    await waitFor(() => expect(JSON.parse(calls("PUT /devices/7/dns/safesearch")[0][1].body)).toEqual({ youtube_restricted: "strict" }));
    await userEvent.click(await screen.findByRole("button", { name: "Use household settings" }));
    await waitFor(() => expect(calls("DELETE /devices/7/dns/safesearch")).toHaveLength(1));
  });
  it("says what the household chose only once it knows", async () => {
    let answer;
    routes["GET /dns/safesearch"] = () => new Promise((resolve) => { answer = resolve; });
    routes["GET /dns/allow"] = { household: [], devices: [] };
    render(<DeviceProtection deviceId={7} />);
    expect(await screen.findByText("Filters out videos meant for adults.")).toBeInTheDocument();
    expect(screen.queryByText(/household setting is/)).toBeNull();
    answer({ enabled: true, youtube_restricted: "moderate", devices: [] });
    expect(await screen.findByText("Filters out videos meant for adults. The household setting is moderate.")).toBeInTheDocument();
    expect(screen.getByText(/Other search engines aren't changed. The household setting is on\./)).toBeInTheDocument();
  });
  it("renders nothing when the backend has neither feature", async () => {
    const { container } = render(<DeviceProtection deviceId={1} />);
    await waitFor(() => expect(api).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});

describe("Spanish strings", () => {
  it("has the required translations", () => {
    expect(es["Safe search"]).toBe("Búsqueda segura");
    expect(es["Always allowed websites"]).toBe("Sitios siempre permitidos");
    expect(es["Check a website"]).toBe("Revisar un sitio web");
    expect(es["Allow"]).toBe("Permitir");
  });
});

describe("review fixes", () => {
  it("shows device names for device-scoped allowed entries in the household list", async () => {
    routes["GET /dns/allow"] = { household: [], devices: [{ id: 1, domain: "a.example.com", scope: "device", device_id: 7, remaining_seconds: null }] };
    routes["GET /devices"] = [{ id: 7, name: "Kids iPad" }];
    render(<AllowedWebsites />);
    expect(await screen.findByText(/Kids iPad/)).toBeInTheDocument();
  });
  it("moves focus to the threat warning", async () => {
    routes["GET /dns/check"] = threat;
    render(<WebsiteCheck />);
    await userEvent.type(screen.getByLabelText("Website to check"), "evil.test");
    await userEvent.click(screen.getByRole("button", { name: "Check" }));
    await userEvent.click(await screen.findByRole("button", { name: "Allow this website" }));
    await waitFor(() => expect(screen.getByRole("alertdialog")).toHaveFocus());
  });
});
