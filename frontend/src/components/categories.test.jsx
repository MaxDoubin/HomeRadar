import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api", () => ({ api: vi.fn() }));
import { api } from "../api";
import { DeviceCategories } from "./DeviceCategories";
import { PersonCategories } from "./PersonCategories";
import { ToastProvider } from "./Toast";
import { WebsiteCheck } from "./WebsiteCheck";
import { WhatToBlock } from "./WhatToBlock";
import { blockedLine, Family } from "../pages/Family";
import { CATEGORIES, PRESETS } from "../lib/categories";
import { setLanguage, t } from "../lib/i18n";
import { serverText } from "../lib/serverText";

const IDS = ["threat", "ads_trackers", "adult", "gambling", "social", "gaming", "streaming"];
const homeRow = (id, over = {}) => ({
  id, name: id, description: "", enabled: ["threat", "ads_trackers"].includes(id), always_on: id === "threat",
  domain_count: 100, list_state: "ready", device_overrides_count: 0, people_count: 0, blocked_24h: 0, ...over,
});
const home = (over = {}, extra = {}) => ({ protection_on: true, categories: IDS.map((id) => homeRow(id, over[id])), ...extra });
const choiceRow = (id, mode = "inherit", household = id === "ads_trackers") => ({
  id, name: id, always_on: id === "threat", household_enabled: id === "threat" || household, mode, effective_enabled: false,
});
const PRESET_LIST = [
  { id: "young_child", blocks: ["ads_trackers", "adult", "gambling", "social"] },
  { id: "teen", blocks: ["adult", "gambling"] },
  { id: "adult", blocks: [] },
];
const mia = { id: 5, name: "Mia", role: "kid", device_ids: [1], schedule: {}, blocked_categories: ["ads_trackers"], category_choices: {} };
const personReply = (modes = {}, over = {}) => ({
  person: { ...mia, blocked_categories: ["ads_trackers", ...Object.keys(modes).filter((id) => modes[id] === "on" && id !== "ads_trackers")] },
  categories: IDS.map((id) => choiceRow(id, modes[id])), device_choices: [], presets: PRESET_LIST, protection_on: true, ...over,
});

// Routes the mocked api() by "METHOD path"; a function gets the parsed body.
function route(map) {
  const writes = [];
  api.mockImplementation(async (path, options = {}) => {
    const key = `${options.method || "GET"} ${path}`;
    const body = options.body ? JSON.parse(options.body) : undefined;
    if (options.method) writes.push([key, body]);
    if (!(key in map)) throw Object.assign(new Error("Not found"), { status: 404 });
    const value = typeof map[key] === "function" ? await map[key](body) : map[key];
    if (value instanceof Error) throw value;
    return value;
  });
  return writes;
}
const failure = (message, status = 500) => Object.assign(new Error(message), { status });
const show = (ui) => render(<ToastProvider>{ui}</ToastProvider>);

beforeEach(() => { api.mockReset(); setLanguage("en"); });
afterEach(() => setLanguage("en"));

describe("What to block, for the home", () => {
  it("lists every kind with a labelled switch, and none for malware", async () => {
    route({ "GET /dns/categories": home({ social: { blocked_24h: 1, device_overrides_count: 2, people_count: 1 }, ads_trackers: { blocked_24h: 1234 } }) });
    show(<WhatToBlock />);
    expect(await screen.findByRole("switch", { name: "Ads & trackers" })).toBeChecked();
    expect(screen.getAllByRole("switch")).toHaveLength(6);
    expect(screen.getByRole("switch", { name: "Social media" })).not.toBeChecked();
    expect(screen.getByRole("switch", { name: "Social media" })).toHaveAccessibleDescription(/Facebook/);
    expect(screen.queryByRole("switch", { name: "Malware & phishing" })).not.toBeInTheDocument();
    expect(screen.getByText("Always on")).toBeInTheDocument();
    expect(screen.getByText("1 blocked in the last 24 hours · 2 devices have their own choice · 1 person has their own choice")).toBeInTheDocument();
    expect(screen.getByText(/^1,234 blocked in the last 24 hours$/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Update lists" })).not.toBeInTheDocument();
  });

  it("changes at once, saves, confirms, and warns about a broad kind", async () => {
    let finish;
    const writes = route({ "GET /dns/categories": home(), "POST /dns/categories/social": () => new Promise((resolve) => { finish = resolve; }) });
    show(<WhatToBlock />);
    const social = await screen.findByRole("switch", { name: "Social media" });
    await userEvent.click(social);
    expect(social).toBeChecked();
    await userEvent.click(social); // still saving: a second tap must not send a second change
    expect(screen.getByText(/Some apps other people at home use may stop working too/)).toBeInTheDocument();
    await act(async () => finish({ id: "social", enabled: true }));
    expect(await screen.findByText("Social media: now blocked at home.")).toBeInTheDocument();
    expect(writes).toEqual([["POST /dns/categories/social", { enabled: true }]]);
    await userEvent.click(screen.getByRole("button", { name: "OK, got it" }));
    expect(screen.queryByText(/Some apps other people/)).not.toBeInTheDocument();
  });

  it("does not warn about a narrow kind", async () => {
    route({ "GET /dns/categories": home(), "POST /dns/categories/gambling": {} });
    show(<WhatToBlock />);
    await userEvent.click(await screen.findByRole("switch", { name: "Gambling" }));
    expect(await screen.findByText("Gambling: now blocked at home.")).toBeInTheDocument();
    expect(screen.queryByText(/may stop working/)).not.toBeInTheDocument();
  });

  it("goes back and says why when it could not be saved", async () => {
    route({ "GET /dns/categories": home(), "POST /dns/categories/gaming": failure("Home Radar is busy.", 503) });
    show(<WhatToBlock />);
    const gaming = await screen.findByRole("switch", { name: "Gaming" });
    await userEvent.click(gaming);
    await waitFor(() => expect(gaming).not.toBeChecked());
    const row = gaming.closest("li");
    expect(within(row).getByRole("alert")).toHaveTextContent("Couldn't save that, so nothing changed. Home Radar is busy.");
    expect(screen.queryByText(/may stop working/)).not.toBeInTheDocument();
  });

  it("explains that nothing is blocked while protection is off", async () => {
    route({ "GET /dns/categories": home({}, { protection_on: false }) });
    show(<WhatToBlock />);
    expect(await screen.findByText(/nothing is blocked right now\. Your choices are saved/)).toBeInTheDocument();
  });

  it("offers to download a missing list, and asks for the ads list only when that is missing", async () => {
    let state = "not_downloaded";
    const writes = route({
      "GET /dns/categories": () => home({ threat: { domain_count: state === "ready" ? 9 : 0, list_state: state }, adult: { enabled: true, list_state: state === "ready" ? "ready" : "starter" }, gambling: { list_state: "starter" } }),
      "POST /dns/categories/update": () => { state = "ready"; return { sources: [{ ok: true }] }; },
    });
    show(<WhatToBlock />);
    expect(await screen.findByText(/nothing of this kind can be blocked right now/)).toBeInTheDocument();
    // Said for adult, which is on, not for gambling, which nobody blocks.
    expect(screen.getAllByText(/Only the best-known sites for now/)).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Update lists" }));
    expect((await screen.findAllByText("The lists are up to date.")).length).toBeGreaterThan(0);
    expect(screen.queryByText(/nothing of this kind can be blocked right now/)).not.toBeInTheDocument();
    expect(writes.map(([key]) => key)).toEqual(["POST /dns/categories/update"]);
  });

  it("is honest when only some lists, or none, could be downloaded", async () => {
    let sources = [{ ok: true }, { ok: false }];
    const writes = route({
      "GET /dns/categories": home({ ads_trackers: { domain_count: 40, list_state: "starter" } }),
      "POST /dns/categories/update": () => ({ sources }), "POST /blocklists/update": () => ({ sources }),
    });
    show(<WhatToBlock />);
    await userEvent.click(await screen.findByRole("button", { name: "Update lists" }));
    expect(await screen.findByText(/Some lists couldn't be downloaded/)).toBeInTheDocument();
    expect(writes.map(([key]) => key)).toEqual(["POST /dns/categories/update", "POST /blocklists/update"]);
    sources = [{ ok: false }];
    await userEvent.click(screen.getByRole("button", { name: "Update lists" }));
    expect(await screen.findByText(/The lists couldn't be downloaded/)).toBeInTheDocument();
  });

  it("offers a retry on error, and hides on a Home Radar without categories", async () => {
    let reply = failure("boom");
    route({ "GET /dns/categories": () => reply });
    const { unmount } = show(<WhatToBlock />);
    expect(await screen.findByText("Couldn't load what is being blocked.")).toBeInTheDocument();
    reply = home();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("switch", { name: "Gaming" })).toBeInTheDocument();
    unmount();
    route({});
    const { container } = show(<WhatToBlock />);
    await waitFor(() => expect(container.querySelector(".what-to-block")).toBeNull());
  });
});

describe("What to block, for one device", () => {
  const reply = (over = {}) => ({ device_id: 7, person: null, protection_on: true, categories: IDS.map((id) => choiceRow(id)), ...over });

  it("offers same as home, block and allow, but never for malware", async () => {
    const writes = route({ "GET /devices/7/dns/categories": reply(), "PUT /devices/7/dns/categories/gaming": {} });
    show(<DeviceCategories deviceId={7} />);
    const gaming = await screen.findByRole("combobox", { name: "Gaming" });
    expect(within(gaming).getAllByRole("option").map((o) => o.textContent)).toEqual(["Same as home (allowed)", "Block", "Allow"]);
    expect(within(screen.getByRole("combobox", { name: "Ads & trackers" })).getAllByRole("option")[0]).toHaveTextContent("Same as home (blocked)");
    expect(screen.queryByRole("combobox", { name: "Malware & phishing" })).not.toBeInTheDocument();
    await userEvent.selectOptions(gaming, "on");
    expect(await within(gaming.closest("li")).findByText("Saved.")).toBeInTheDocument();
    expect(screen.getByText(/Some apps may stop working/)).toBeInTheDocument();
    expect(writes).toEqual([["PUT /devices/7/dns/categories/gaming", { mode: "on" }]]);
  });

  it("names the person it follows, and goes back when saving fails", async () => {
    route({
      "GET /devices/7/dns/categories": reply({ person: { id: 5, name: "Mia", choices: { social: "on", ads_trackers: "off" } } }),
      "PUT /devices/7/dns/categories/social": failure("Request failed (500)"),
    });
    show(<DeviceCategories deviceId={7} />);
    const social = await screen.findByRole("combobox", { name: "Social media" });
    expect(within(social).getAllByRole("option")[0]).toHaveTextContent("Same as Mia (blocked)");
    expect(within(screen.getByRole("combobox", { name: "Ads & trackers" })).getAllByRole("option")[0]).toHaveTextContent("Same as Mia (allowed)");
    await userEvent.selectOptions(social, "off");
    expect(await screen.findByRole("alert")).toHaveTextContent("so nothing changed");
    expect(social).toHaveValue("inherit");
  });
});

describe("What to block, for a person", () => {
  const open = (props = {}) => show(<PersonCategories person={mia} onClose={() => {}} {...props} />);

  it("lists exactly what each age turns on, applies it, and can undo it", async () => {
    const onSaved = vi.fn();
    const modes = { streaming: "on" };
    const writes = route({
      "GET /people/5/categories": () => personReply(modes),
      "PUT /people/5/categories": ({ choices }) => { Object.assign(modes, choices); return personReply(modes); },
    });
    open({ onSaved });
    const child = await screen.findByRole("button", { name: /Young child/ });
    expect(child).toHaveTextContent("Blocks ads and trackers, adult content, gambling, and social media. Everything else is the same as home.");
    expect(screen.getByRole("button", { name: /^Teen/ })).toHaveTextContent("Blocks adult content and gambling.");
    expect(screen.getByRole("button", { name: /^Adult/ })).toHaveTextContent("Blocks nothing extra.");
    expect(child).toHaveAttribute("aria-pressed", "false");

    await userEvent.click(child);
    expect(await screen.findByText(/Mia now has the "Young child" starting point/)).toBeInTheDocument();
    expect(writes[0][1]).toEqual({ choices: { ads_trackers: "on", adult: "on", gambling: "on", social: "on", streaming: "inherit" } });
    expect(child).toHaveAttribute("aria-pressed", "true");
    expect(onSaved.mock.calls[0][0].blocked_categories).toContain("social");

    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(await screen.findByText("Put back the way it was.")).toBeInTheDocument();
    expect(writes[1][1]).toEqual({ choices: { ads_trackers: "inherit", adult: "inherit", gambling: "inherit", social: "inherit", streaming: "on" } });
  });

  it("saves one choice and goes back when that fails", async () => {
    route({ "GET /people/5/categories": personReply(), "PUT /people/5/categories": failure("This action is turned off in the public demo.", 403) });
    open();
    const gaming = await screen.findByRole("combobox", { name: "Gaming" });
    await userEvent.selectOptions(gaming, "on");
    expect(await screen.findByRole("alert")).toHaveTextContent("turned off in the public demo");
    expect(gaming).toHaveValue("inherit");
  });

  it("shows devices that differ and can bring one back in line", async () => {
    let device_choices = [{ device_id: 1, device_name: "Tablet", category: "social", mode: "off" }];
    const writes = route({
      "GET /people/5/categories": () => personReply({ social: "on" }, { device_choices }),
      "PUT /devices/1/dns/categories/social": () => { device_choices = []; return {}; },
    });
    open();
    expect(await screen.findByText("Tablet: Social media is allowed")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Use Mia's choice for Social media on Tablet" }));
    expect(await screen.findByText("Tablet now follows Mia's choice.")).toBeInTheDocument();
    expect(screen.queryByText("Tablet: Social media is allowed")).not.toBeInTheDocument();
    expect(writes).toEqual([["PUT /devices/1/dns/categories/social", { mode: "inherit" }]]);
  });

  it("opens from the Family card, closes with Escape and gives focus back", async () => {
    route({ "GET /people": [mia], "GET /devices": [], "GET /people/5/categories": personReply() });
    render(<Family />);
    const card = await screen.findByRole("listitem", { name: "Mia" });
    expect(within(card).getByText("Set to block: ads and trackers")).toBeInTheDocument();
    const button = within(card).getByRole("button", { name: "What to block for Mia" });
    await userEvent.click(button);
    expect(await screen.findByRole("dialog", { name: "What to block for Mia" })).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(button).toHaveFocus();
  });

  it("words the card line honestly", () => {
    expect(blockedLine({ blocked_categories: [] })).toBe("Set to block: only malware and phishing");
    expect(blockedLine({})).toBe("");
  });
});

describe("Check a website, by kind and by whose choice", () => {
  const answer = (over) => ({ domain: "instagram.com", device_id: null, blocked: true, category: "social", overridable: true, needs_confirm: false, allowed_by: null, matched_rule: "instagram.com", protection_on: true, exempt: null, ...over });
  const check = async (props) => {
    show(<WebsiteCheck {...props} />);
    await userEvent.type(screen.getByRole("textbox", { name: "Website to check" }), "instagram.com");
    await userEvent.click(screen.getByRole("button", { name: "Check" }));
  };

  it.each([
    ["home", "It's on the social media list, which is blocked for everyone at home.", "Protection page"],
    ["person", "It's on the social media list, which is blocked for Mia.", "Family page"],
    ["device", "It's on the social media list, which is blocked for this device only.", "device's own page"],
  ])("names the %s", async (scope, sentence, where) => {
    route({ "GET /dns/check?domain=instagram.com&device_id=7": answer({ decided_by: { scope, person_id: 5, person_name: "Mia" } }) });
    await check({ deviceId: 7 });
    expect(await screen.findByText(sentence)).toBeInTheDocument();
    expect(screen.getByText(new RegExp(where))).toBeInTheDocument();
  });

  it("can ask again for one device, and allows for that device", async () => {
    route({
      "GET /devices": [{ id: 7, display_name: "Tablet" }],
      "GET /dns/check?domain=instagram.com": answer({ blocked: false, category: null }),
      "GET /dns/check?domain=instagram.com&device_id=7": answer({ decided_by: { scope: "person", person_id: 5, person_name: "Mia" } }),
    });
    await check();
    expect(await screen.findByText("is not blocked", { exact: false })).toBeInTheDocument();
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Check it for" }), "7");
    expect(await screen.findByText(/which is blocked for Mia/)).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Allow for" })).toHaveValue("7");
  });

  it("explains an exemption and that protection is off", async () => {
    route({ "GET /dns/check?domain=instagram.com&device_id=7": answer({ blocked: false, category: null, protection_on: false, exempt: { category: "social", decided_by: { scope: "person", person_name: "Mia" } } }) });
    await check({ deviceId: 7 });
    expect(await screen.findByText("It's on the social media list, which is blocked at home but allowed for Mia.")).toBeInTheDocument();
    expect(screen.getByText(/this is what would happen once it is on/)).toBeInTheDocument();
  });
});

describe("in Spanish", () => {
  it("has a translation for every kind and every age", () => {
    setLanguage("es");
    for (const { label, inline, about } of Object.values(CATEGORIES)) {
      expect(t(about)).not.toBe(about);
      if (label !== "Streaming") { expect(t(label)).not.toBe(label); expect(t(inline)).not.toBe(inline); }
    }
    for (const { label } of Object.values(PRESETS)) expect(t(label)).not.toBe(label);
  });

  it("shows the home, the person and the timeline in Spanish", async () => {
    setLanguage("es");
    route({ "GET /dns/categories": home(), "GET /people/5/categories": personReply() });
    const { unmount } = show(<WhatToBlock />);
    expect(await screen.findByRole("switch", { name: "Redes sociales" })).toBeInTheDocument();
    unmount();
    show(<PersonCategories person={mia} onClose={() => {}} />);
    expect(await screen.findByRole("button", { name: /Niña o niño pequeño/ })).toHaveTextContent("Bloquea anuncios y rastreadores, contenido para adultos, apuestas y redes sociales.");
    expect(serverText("Social media is now blocked for everyone at home")).toBe("Redes sociales: ahora se bloquea para todos en casa");
    expect(serverText("Gaming is now allowed for Mia")).toBe("Videojuegos: ahora se permite para Mia");
  });
});
