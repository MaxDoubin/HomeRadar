import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api", () => ({ api: vi.fn() }));
import { api } from "../api";
import { DeviceCategories } from "./DeviceCategories";
import { PersonCategories } from "./PersonCategories";
import { ToastProvider } from "./Toast";
import { WebsiteCheck } from "./WebsiteCheck";
import { WhatToBlock } from "./WhatToBlock";
import { blockedLine, differsLine, Family } from "../pages/Family";
import { LIST_REFRESH_MS } from "../hooks/useListRefresh";
import { CATEGORIES, PRESETS } from "../lib/categories";
import { setLanguage, t } from "../lib/i18n";
import { translateBackend } from "../lib/backendText";

const IDS = ["threat", "ads_trackers", "adult", "gambling", "social", "gaming", "streaming"];
const homeRow = (id, over = {}) => ({
  id, name: id, description: "", enabled: ["threat", "ads_trackers"].includes(id), always_on: id === "threat",
  domain_count: 100, list_state: "ready", device_overrides_count: 0, people_count: 0, people: [], blocked_24h: 0, ...over,
});
const home = (over = {}, extra = {}) => ({ protection_on: true, categories: IDS.map((id) => homeRow(id, over[id])), ...extra });
const choiceRow = (id, mode = "inherit", household = id === "ads_trackers") => ({
  id, name: id, always_on: id === "threat", household_enabled: id === "threat" || household, mode, effective_enabled: false, list_state: "ready",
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
// A save the test answers when it wants to: slow() is the handler, finish() lets the oldest go.
function slowSaves(reply = () => ({})) {
  const waiting = [];
  return {
    handler: (body) => new Promise((resolve, reject) => { waiting.push({ body, resolve: () => resolve(reply(body)), reject }); }),
    waiting,
    finish: () => act(async () => { waiting.shift().resolve(); }),
    fail: (error) => act(async () => { waiting.shift().reject(error); }),
  };
}
const failure = (message, status = 500) => Object.assign(new Error(message), { status });
const show = (ui) => render(<ToastProvider>{ui}</ToastProvider>);

beforeEach(() => { api.mockReset(); setLanguage("en"); });
afterEach(() => setLanguage("en"));

describe("What to block, for the home", () => {
  it("lists every kind with a labelled switch, and none for malware", async () => {
    route({ "GET /dns/categories": home({
      social: { blocked_24h: 1, device_overrides_count: 2, people_count: 3, people: [{ person_id: 1, name: "Leo", mode: "on" }, { person_id: 3, name: "Mom", mode: "off" }, { person_id: 2, name: "Sofia", mode: "on" }] },
      ads_trackers: { blocked_24h: 1234, people_count: 1, people: [{ person_id: 3, name: "Mom", mode: "off" }] },
      gambling: { people_count: 4, people: ["A", "B", "C", "D"].map((name, i) => ({ person_id: i, name, mode: "on" })) },
     }) });
    show(<WhatToBlock />);
    expect(await screen.findByRole("switch", { name: "Block ads and trackers" })).toBeChecked();
    expect(screen.getAllByRole("switch")).toHaveLength(6);
    expect(screen.getByRole("switch", { name: "Block social media" })).not.toBeChecked();
    expect(screen.getByRole("switch", { name: "Block social media" })).toHaveAccessibleDescription(/Facebook/);
    expect(screen.queryByRole("switch", { name: "Block malware and phishing" })).not.toBeInTheDocument();
    expect(screen.getByText("Always blocked")).toBeInTheDocument();
    expect(screen.getByText("Blocked for Leo and Sofia · 2 devices have their own choice · 1 blocked in the last 24 hours")).toBeInTheDocument();
    expect(screen.getByText(/^Allowed for Mom · 1,234 blocked in the last 24 hours$/)).toBeInTheDocument();
    expect(screen.getByText(/^Blocked for 4 people/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Update lists" })).not.toBeInTheDocument();
  });

  it("changes at once, saves, confirms, and warns about a broad kind", async () => {
    const slow = slowSaves();
    const writes = route({ "GET /dns/categories": home(), "POST /dns/categories/social": slow.handler });
    show(<WhatToBlock />);
    const social = await screen.findByRole("switch", { name: "Block social media" });
    await userEvent.click(social);
    expect(social).toBeChecked();
    expect(screen.getByText(/Some apps other people at home use may stop working too/)).toBeInTheDocument();
    await slow.finish();
    expect(await screen.findByText("Social media: now blocked at home.")).toBeInTheDocument();
    expect(writes).toEqual([["POST /dns/categories/social", { enabled: true }]]);
    await userEvent.click(screen.getByRole("button", { name: "OK, got it" }));
    expect(screen.queryByText(/Some apps other people/)).not.toBeInTheDocument();
    expect(social).toHaveFocus(); // the button is gone, so its switch takes over
  });

  it("keeps every tap, in order, and reports only where it ended", async () => {
    const slow = slowSaves();
    const writes = route({ "GET /dns/categories": home(), "POST /dns/categories/social": slow.handler, "POST /dns/categories/gambling": slow.handler });
    show(<WhatToBlock />);
    const social = await screen.findByRole("switch", { name: "Block social media" });
    await userEvent.click(social);
    await userEvent.click(social);
    await userEvent.click(screen.getByRole("switch", { name: "Block gambling" }));
    expect(social).not.toBeChecked();
    await slow.finish(); await slow.finish(); await slow.finish();
    expect(await screen.findByText("Social media: no longer blocked at home.")).toBeInTheDocument();
    expect(screen.queryByText("Social media: now blocked at home.")).not.toBeInTheDocument();
    expect(await screen.findByText("Gambling: now blocked at home.")).toBeInTheDocument();
    expect(writes).toEqual([["POST /dns/categories/social", { enabled: true }], ["POST /dns/categories/social", { enabled: false }], ["POST /dns/categories/gambling", { enabled: true }]]);
  });

  it("does not warn about a narrow kind", async () => {
    route({ "GET /dns/categories": home(), "POST /dns/categories/gambling": {} });
    show(<WhatToBlock />);
    await userEvent.click(await screen.findByRole("switch", { name: "Block gambling" }));
    expect(await screen.findByText("Gambling: now blocked at home.")).toBeInTheDocument();
    expect(screen.queryByText(/may stop working/)).not.toBeInTheDocument();
  });

  it("goes back and says why when it could not be saved", async () => {
    route({ "GET /dns/categories": home(), "POST /dns/categories/gaming": failure("Home Radar is busy.", 503) });
    show(<WhatToBlock />);
    const gaming = await screen.findByRole("switch", { name: "Block gaming" });
    await userEvent.click(gaming);
    await waitFor(() => expect(gaming).not.toBeChecked());
    const row = gaming.closest("li");
    expect(within(row).getByRole("alert")).toHaveTextContent("Couldn't save that, so nothing changed. Home Radar is busy.");
    expect(screen.queryByText(/may stop working/)).not.toBeInTheDocument();
  });

  it("explains that nothing is blocked while protection is off", async () => {
    route({ "GET /dns/categories": home({}, { protection_on: false }) });
    const onSetUp = vi.fn();
    show(<WhatToBlock onSetUp={onSetUp} />);
    expect(await screen.findByText(/nothing is blocked right now\. Your choices are saved/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Set up protection" }));
    expect(onSetUp).toHaveBeenCalledTimes(1);
  });

  it("offers to download a missing list, and asks for the ads list only when that is missing", async () => {
    let state = "not_downloaded";
    let release;
    const download = new Promise((resolve) => { release = resolve; });
    const writes = route({
      "GET /dns/categories": () => home({ threat: { domain_count: state === "ready" ? 9 : 0, list_state: state }, adult: { enabled: true, list_state: state === "ready" ? "ready" : "starter" }, gambling: { list_state: "starter" } }),
      "POST /dns/categories/update": async () => { await download; state = "ready"; return { sources: [{ ok: true }] }; },
    });
    show(<WhatToBlock />);
    expect(await screen.findByText(/nothing of this kind can be blocked right now/)).toBeInTheDocument();
    // It must not look safe while it blocks nothing.
    expect(screen.getByText("Waiting for its list")).toBeInTheDocument();
    expect(screen.queryByText("Always blocked")).not.toBeInTheDocument();
    expect(screen.getAllByText(/only the best-known sites are blocked for now/)).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Update lists" }));
    const busy = screen.getByRole("button", { name: "Updating…" });
    expect(busy).toHaveFocus();
    await userEvent.click(busy); // already on it
    await act(async () => release());
    expect((await screen.findAllByText("The lists are up to date.")).length).toBeGreaterThan(0);
    expect(document.activeElement).toHaveTextContent("The lists are up to date.");
    expect(screen.getByText("Always blocked")).toBeInTheDocument();
    expect(screen.queryByText(/nothing of this kind can be blocked right now/)).not.toBeInTheDocument();
    expect(writes.map(([key]) => key)).toEqual(["POST /dns/categories/update"]);
  });

  it("says nothing about a list nobody needs, and once about any number that are missing", async () => {
    route({ "GET /dns/categories": home({ gambling: { list_state: "starter" } }) });
    const { unmount } = show(<WhatToBlock />);
    await screen.findByRole("switch", { name: "Block gambling" });
    expect(screen.queryByRole("button", { name: "Update lists" })).not.toBeInTheDocument();
    unmount();
    route({ "GET /dns/categories": home({ ads_trackers: { list_state: "starter" }, adult: { list_state: "starter", enabled: true }, gambling: { list_state: "starter", enabled: true } }) });
    show(<WhatToBlock />);
    expect(await screen.findAllByText(/only the best-known sites are blocked for now/)).toHaveLength(1);
  });

  it("notices by itself when a missing list has arrived", async () => {
    vi.useFakeTimers();
    try {
      let list_state = "starter";
      route({ "GET /dns/categories": () => home({ ads_trackers: { list_state } }) });
      show(<WhatToBlock />);
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      expect(screen.getByText(/only the best-known sites/)).toBeInTheDocument();
      list_state = "ready";
      await act(async () => { await vi.advanceTimersByTimeAsync(LIST_REFRESH_MS); });
      expect(screen.queryByText(/only the best-known sites/)).not.toBeInTheDocument();
      const asked = api.mock.calls.length;
      await act(async () => { await vi.advanceTimersByTimeAsync(3 * LIST_REFRESH_MS); });
      expect(api.mock.calls.length).toBe(asked);
    } finally {
      vi.useRealTimers();
    }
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
    expect(await screen.findByRole("switch", { name: "Block gaming" })).toBeInTheDocument();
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

  it("never drops a choice made while another is saving", async () => {
    const slow = slowSaves();
    const writes = route({ "GET /devices/7/dns/categories": reply(), "PUT /devices/7/dns/categories/social": slow.handler, "PUT /devices/7/dns/categories/gaming": slow.handler });
    show(<DeviceCategories deviceId={7} />);
    const social = await screen.findByRole("combobox", { name: "Social media" });
    const gaming = screen.getByRole("combobox", { name: "Gaming" });
    // The arrow keys pass "Block" on the way to "Allow".
    fireEvent.change(social, { target: { value: "on" } });
    await act(async () => {}); // the first save is on its way
    fireEvent.change(social, { target: { value: "off" } });
    fireEvent.change(gaming, { target: { value: "on" } });
    expect(social).toHaveValue("off");
    expect(gaming).toHaveValue("on");
    await slow.finish();
    expect(screen.queryByText("Saved.")).not.toBeInTheDocument(); // "Block" was saved, but is not the answer
    expect(social).toHaveValue("off");
    await slow.finish();
    expect(within(social.closest("li")).getByText("Saved.")).toBeInTheDocument();
    await slow.fail(failure("Request failed (500)"));
    expect(gaming).toHaveValue("inherit");
    expect(within(gaming.closest("li")).getByRole("alert")).toHaveTextContent("so nothing changed");
    expect(social).toHaveValue("off");
    expect(writes.map(([key, body]) => [key.split("/").pop(), body.mode])).toEqual([["social", "on"], ["social", "off"], ["gaming", "on"]]);
  });

  it("says when its choices only cover the best-known sites, and where to turn protection on", async () => {
    const onSetUp = vi.fn();
    const categories = IDS.map((id) => ({ ...choiceRow(id), list_state: id === "adult" ? "starter" : id === "threat" ? "not_downloaded" : "ready" }));
    route({ "GET /devices/7/dns/categories": reply({ categories, protection_on: false, person: { id: 5, name: "Mia", choices: { adult: "on" } } }) });
    show(<DeviceCategories deviceId={7} onSetUp={onSetUp} />);
    expect(await screen.findByText(/only the best-known sites are blocked for now/)).toBeInTheDocument();
    expect(screen.getByText("Waiting for its list")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Set up protection" }));
    expect(onSetUp).toHaveBeenCalled();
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
    const undo = { choices: { ads_trackers: "inherit", adult: "inherit", gambling: "inherit", social: "inherit", streaming: "on" }, device_choices: [{ device_id: 1, category: "social", mode: "on" }] };
    const writes = route({
      "GET /people/5/categories": () => personReply(modes),
      "PUT /people/5/categories": ({ choices }) => { Object.assign(modes, choices); return { ...personReply(modes), undo }; },
    });
    open({ onSaved });
    const child = await screen.findByRole("button", { name: /^Kid/ });
    expect(child).toHaveTextContent("Blocks ads and trackers, adult content, gambling, and social media. Everything else is the same as home.");
    expect(screen.getByRole("button", { name: /^Teen/ })).toHaveTextContent("Blocks adult content and gambling.");
    expect(screen.getByRole("button", { name: /^Adult/ })).toHaveTextContent("Blocks nothing extra.");
    expect(child).toHaveTextContent("Matches Mia's profile");
    expect(screen.getAllByText("Matches Mia's profile")).toHaveLength(1);
    expect(child).toHaveAttribute("aria-pressed", "false");

    await userEvent.click(child);
    expect(await screen.findByText(/Mia now has the "Kid" starting point/)).toBeInTheDocument();
    expect(screen.getByText("Social media is now blocked, so some message or school apps may stop working.")).toBeInTheDocument();
    expect(writes[0][1]).toEqual({ choices: { ads_trackers: "on", adult: "on", gambling: "on", social: "on", streaming: "inherit" } });
    expect(child).toHaveAttribute("aria-pressed", "true");
    expect(onSaved.mock.calls[0][0].blocked_categories).toContain("social");

    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(await screen.findByText("Put back the way it was.")).toBeInTheDocument();
    expect(writes[1][1]).toEqual(undo); // single devices' own choices are put back too
    expect(child).toHaveFocus();
  });

  it("ticks no age until one was chosen", async () => {
    const writes = route({ "GET /people/5/categories": personReply() });
    open();
    const adult = await screen.findByRole("button", { name: /^Adult/ });
    expect(screen.queryByRole("button", { pressed: true })).not.toBeInTheDocument();
    await userEvent.click(adult);
    expect(await screen.findByText('Mia already has the "Adult" starting point.')).toBeInTheDocument();
    expect(adult).toHaveAttribute("aria-pressed", "true");
    expect(writes).toEqual([]);
  });

  it("keeps a choice made while an age is still saving", async () => {
    const modes = {};
    const slow = slowSaves(({ choices }) => { Object.assign(modes, choices); return { ...personReply(modes), undo: { choices: {}, device_choices: [] } }; });
    route({ "GET /people/5/categories": () => personReply(modes), "PUT /people/5/categories": slow.handler });
    open();
    await userEvent.click(await screen.findByRole("button", { name: /^Teen/ }));
    const adult = screen.getByRole("combobox", { name: "Adult content" });
    fireEvent.change(adult, { target: { value: "off" } });
    await slow.finish();
    expect(adult).toHaveValue("off");
    expect(screen.queryByRole("button", { name: "Undo" })).not.toBeInTheDocument(); // it would undo the later choice
    await slow.finish();
    expect(adult).toHaveValue("off");
    expect(modes).toMatchObject({ adult: "off", gambling: "on" });
    expect(within(adult.closest("li")).getByText("Saved.")).toBeInTheDocument();
  });

  it("keeps the keyboard in the dialog when a button goes away", async () => {
    const all = [{ device_id: 1, device_name: "Tablet", category: "social", mode: "off" }, { device_id: 2, device_name: "Phone", category: "social", mode: "off" }];
    route({
      "GET /people/5/categories": () => personReply({ social: "on" }, { device_choices: all }), "PUT /people/5/categories": () => personReply({ social: "on", gaming: "on" }, { device_choices: all }),
      "PUT /devices/1/dns/categories/social": () => { all.splice(all.findIndex((c) => c.device_id === 1), 1); return {}; },
      "PUT /devices/2/dns/categories/social": () => { all.splice(all.findIndex((c) => c.device_id === 2), 1); return {}; },
    });
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Use Mia's choice for Social media on Tablet" }));
    await screen.findByText("Tablet now follows Mia's choice.");
    expect(screen.getByRole("button", { name: "Use Mia's choice for Social media on Phone" })).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    await screen.findByText("Phone now follows Mia's choice.");
    expect(screen.getByRole("button", { name: "Done" })).toHaveFocus();
    const gaming = screen.getByRole("combobox", { name: "Gaming" });
    await userEvent.selectOptions(gaming, "on");
    await userEvent.click(await screen.findByRole("button", { name: "OK, got it" }));
    expect(gaming).toHaveFocus();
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

  it("leads from the dialog to the Protection page", async () => {
    const onNavigate = vi.fn();
    route({ "GET /people": [mia], "GET /devices": [], "GET /people/5/categories": personReply({}, { protection_on: false }) });
    render(<Family onNavigate={onNavigate} />);
    await userEvent.click(await screen.findByRole("button", { name: "What to block for Mia" }));
    await userEvent.click(await screen.findByRole("button", { name: "Set up protection" }));
    expect(onNavigate).toHaveBeenCalledWith("Protection");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("words the card line honestly", () => {
    expect(differsLine({ differing_devices: [{ device_id: 1, device_name: "Sofia's laptop" }] })).toBe("Sofia's laptop is different.");
    expect(differsLine({ differing_devices: [{ device_id: 1 }, { device_id: 2 }] })).toBe("2 devices are different.");
    expect(differsLine({ differing_devices: [] })).toBe("");
    expect(differsLine({})).toBe("");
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
    route({ "GET /dns/check?domain=instagram.com&device_id=7&trace=1": answer({ decided_by: { scope, person_id: 5, person_name: "Mia" } }) });
    await check({ deviceId: 7 });
    expect(await screen.findByText(sentence)).toBeInTheDocument();
    expect(screen.getByText(new RegExp(where))).toBeInTheDocument();
  });

  it("can ask again for one device, and allows for that device", async () => {
    route({
      "GET /devices": [{ id: 7, display_name: "Tablet" }],
      "GET /dns/check?domain=instagram.com&trace=1": answer({ blocked: false, category: null }),
      "GET /dns/check?domain=instagram.com&device_id=7&trace=1": answer({ decided_by: { scope: "person", person_id: 5, person_name: "Mia" } }),
    });
    await check();
    expect(await screen.findByText("is not blocked", { exact: false })).toBeInTheDocument();
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Check for" }), "7");
    await userEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByText(/which is blocked for Mia/)).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Allow for" })).toHaveValue("7");
  });

  it("explains a device that may do what its owner may not", async () => {
    route({ "GET /dns/check?domain=instagram.com&device_id=7&trace=1": answer({ blocked: false, category: null, exempt: { category: "social", decided_by: { scope: "device" }, blocked_for: { scope: "person", person_id: 5, person_name: "Mia" } } }) });
    await check({ deviceId: 7 });
    expect(await screen.findByText("It's on the social media list, which is blocked for Mia but allowed on this device.")).toBeInTheDocument();
  });

  // Every reason a lookup can be blocked for, as the appliance reports it.
  it.each([
    [{ category: "social", decided_by: { scope: "home" } }, "Está en la lista de redes sociales, que se bloquea para todos en casa."],
    [{ category: "gambling", decided_by: { scope: "person", person_name: "Mia" } }, "Está en la lista de apuestas, que se bloquea para Mia."],
    [{ category: "gaming", decided_by: { scope: "device" } }, "Está en la lista de videojuegos, que se bloquea solo en este dispositivo."],
    [{ category: "threat", decided_by: { scope: "always" } }, /^Está en una lista de sitios .*, así que Home Radar evita/],
    [{ category: "policy", reason: "scheduled pause 20:30:00-07:00:00", source_list: "device schedule", bedtime_until: "07:00" }, /^Es hora de dormir en este dispositivo \(hasta 7:00 a\. ?m\.\)\.$/],
    [{ category: "policy", reason: "internet paused for device", overridable: false, explanation: "This device is paused, so allowing a website won't help until that changes." }, "Este dispositivo está en pausa, así que permitir un sitio web no servirá hasta que eso cambie."],
    [{ category: "policy", reason: "device blocked by household", overridable: false, explanation: "This device is blocked by your household, so allowing a website won't help until that changes." }, "Este dispositivo está bloqueado por tu hogar, así que permitir un sitio web no servirá hasta que eso cambie."],
    [{ category: "policy", reason: "custom device domain rule" }, "Está en la lista de sitios bloqueados de este dispositivo."],
    [{ category: "policy", reason: "something new" }, "Está bloqueado por una regla del hogar, como la hora de dormir o un bloqueo personalizado."],
    [{ category: "quarantine", overridable: false, explanation: "This device is waiting for your approval, so allowing a website won't help until that changes." }, "Este dispositivo espera tu aprobación, así que permitir un sitio web no servirá hasta que eso cambie."],
    [{ category: "bypass" }, "Las apps pueden usarlo para saltarse Home Radar, y elegiste evitarlo."],
    [{ category: "unheard of" }, "Está en una de las listas de bloqueo de Home Radar."],
  ])("explains %o in Spanish, with no English left", async (over, sentence) => {
    setLanguage("es");
    route({ "GET /dns/check?domain=instagram.com&device_id=7&trace=1": answer({ decided_by: null, ...over }) });
    const { container } = show(<WebsiteCheck deviceId={7} autoCheck initialDomain="instagram.com" />);
    expect(await screen.findByText(sentence)).toBeInTheDocument();
    expect(container.querySelector(".website-result").textContent).not.toMatch(/\b(the|this|your|blocked|because)\b/i);
  });

  // Checking and allowing can be refused too, with a reason the appliance writes in English.
  it.each([
    ["That doesn't look like a website address. Try something like example.com.", 400, /^Eso no parece una dirección web/],
    ["That device wasn't found.", 404, /^No se encontró ese dispositivo\.$/],
    ["Service unavailable", 503, /^No se pudo revisar ese sitio ahora/],
  ])("says in Spanish why a check failed: %s", async (reason, status, sentence) => {
    setLanguage("es");
    route({ "GET /dns/check?domain=instagram.com&device_id=7&trace=1": () => failure(reason, status) });
    const { container } = show(<WebsiteCheck deviceId={7} autoCheck initialDomain="instagram.com" />);
    expect(await screen.findByText(sentence)).toBeInTheDocument();
    expect(container).not.toHaveTextContent(reason);
  });

  it.each([
    ["This device's internet is paused, so allowing a website won't help until you turn its internet back on.", /^El internet de este dispositivo está en pausa/],
    ["This device is blocked by your household, so allowing a website won't help. Approve the device first.", /^Este dispositivo está bloqueado por tu hogar.*Primero aprueba el dispositivo\.$/],
    ["Something new and unknown.", /^No se pudo permitir ese sitio/],
  ])("says in Spanish why it could not be allowed: %s", async (reason, sentence) => {
    setLanguage("es");
    route({
      "GET /dns/check?domain=instagram.com&device_id=7&trace=1": answer({ decided_by: { scope: "home" } }),
      "POST /dns/allow": () => failure(reason, 409),
    });
    show(<WebsiteCheck deviceId={7} autoCheck initialDomain="instagram.com" />);
    await userEvent.click(await screen.findByRole("button", { name: "Permitir este sitio web" }));
    expect(await screen.findByText(sentence)).toBeInTheDocument();
  });

  it("explains an exemption and that protection is off", async () => {
    route({ "GET /dns/check?domain=instagram.com&device_id=7&trace=1": answer({ blocked: false, category: null, protection_on: false, exempt: { category: "social", decided_by: { scope: "person", person_name: "Mia" } } }) });
    await check({ deviceId: 7 });
    expect(await screen.findByText("It's on the social media list, which is blocked at home but allowed for Mia.")).toBeInTheDocument();
    expect(screen.getByText("Protection isn't running, so nothing is being blocked right now.")).toBeInTheDocument();
    expect(screen.getByText("Once it is on, this site would open.")).toBeInTheDocument();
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
    expect(await screen.findByRole("switch", { name: "Bloquear redes sociales" })).toBeInTheDocument();
    unmount();
    show(<PersonCategories person={mia} onClose={() => {}} />);
    expect(await screen.findByRole("button", { name: /^Niño o niña/ })).toHaveTextContent("Bloquea anuncios y rastreadores, contenido para adultos, apuestas y redes sociales.");
    expect(translateBackend("Social media is now blocked for everyone at home")).toBe("Redes sociales: bloqueo activado para todos en casa");
    expect(translateBackend("Gaming is now allowed for Mia")).toBe("Videojuegos: bloqueo desactivado para Mia");
  });

  it("describes an unnamed device in Spanish and never touches a chosen name", async () => {
    setLanguage("es");
    const plug = { display_name: "Espressif smart device", vendor: "Espressif", vendor_name: "Espressif", device_type: "iot_device" };
    const tablet = { display_name: "Kids smart device", custom_name: "Kids smart device", device_type: "tablet" };
    const choice = (device_id, device) => ({ device_id, device_name: device.display_name, device, category: "social", mode: "on" });
    expect(differsLine({ differing_devices: [choice(1, plug)] })).toBe("Dispositivo inteligente Espressif tiene otras opciones.");
    expect(differsLine({ differing_devices: [choice(2, tablet)] })).toContain("Kids smart device");
    route({ "GET /people/5/categories": personReply({}, { device_choices: [choice(1, plug), choice(2, tablet)] }) });
    show(<PersonCategories person={mia} onClose={() => {}} />);
    expect(await screen.findByText(/^Dispositivo inteligente Espressif: /)).toBeInTheDocument();
    expect(screen.getByText(/^Kids smart device: /)).toBeInTheDocument();
  });

  it("never ends a Spanish error in English", async () => {
    setLanguage("es");
    let error = failure("Service unavailable", 503);
    route({ "GET /people/5/categories": personReply(), "PUT /people/5/categories": () => error });
    show(<PersonCategories person={mia} onClose={() => {}} />);
    const gaming = await screen.findByRole("combobox", { name: "Videojuegos" });
    await userEvent.selectOptions(gaming, "on");
    expect(await screen.findByRole("alert")).toHaveTextContent(/^No se pudo guardar, así que nada cambió\. Inténtalo de nuevo en un momento\.$/);
    error = failure("This action is turned off in the public demo.", 403);
    await userEvent.selectOptions(gaming, "off");
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Esta acción está desactivada en la demostración pública."));
  });
});
