import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("./api", () => ({ api: mocks.api, dashboardSocket: () => ({ close: () => {} }), setStoredToken: vi.fn(), reauthenticate: vi.fn() }));

import App from "./App";
import { resetWhatsNewDecision, availableHighlights } from "./components/WhatsNew";
import { pretendAccess } from "./hooks/useAccess";
import { forgetCheckList, wasUpdated } from "./lib/checkList";
import { setLanguage } from "./lib/i18n";
import { MORE_ITEMS, NAV, placeLabel, resolvePlace, TABS } from "./lib/nav";
import { plantSlots } from "./lib/slots";
import { openLine } from "./test/openLine";

const NOW = new Date().toISOString();
const devices = [
  { id: 1, hostname: "leos-tablet", display_name: "Leo's tablet", vendor: "Amazon", ip: "192.168.1.61", mac: "AA:BB:CC:DD:EE:01", device_type: "tablet", is_authorized: 1, trust_score: 92, last_seen: NOW, person_id: 7 },
];
const leo = { id: 7, name: "Leo", role: "kid", emoji: "🦖", device_ids: [1], schedule: {}, paused: false, blocked_categories: [] };
const mom = { id: 8, name: "Mom", role: "adult", device_ids: [], schedule: {}, paused: false };
const covered = { level: "protected", total_devices: 1, protected_devices: 1, devices: [], dns: { listening: true, answering: true }, headline: "" };
const moved = { ...covered, level: "unprotected", protected_devices: 0, headline: "Home Radar's address changed.", address: { state: "moved", address: "192.168.1.50", expected: "192.168.1.20", other_network: false, choices: [] } };

let answers;
const people = (list) => { answers["/people"] = list; };
beforeEach(() => {
  window.localStorage.clear();
  forgetCheckList();
  resetWhatsNewDecision();
  answers = {
    "/dashboard": { status: { security_score: 90, open_alert_count: 0, device_count: 1, dns_enabled: true, demo_mode: true }, devices, alerts: [], traffic: { queries: 12, blocked: 1, timeline: [], top_domains: [{ domain: "ads.example", count: 4, blocked: 4 }] } },
    "/setup": { complete: true },
    "/people": [leo, mom],
    "/devices": devices,
    "/protection/status": covered,
    "/dns/allow": { household: [], devices: [] },
    "/settings": { household_name: "Home", dns_upstream: "1.1.1.1", custom_dns_records: "{}" },
    "/privacy/report?hours=24": { totals: {}, devices: [], top_companies: [] },
  };
  mocks.api.mockReset();
  mocks.api.mockImplementation((path) => (path in answers ? Promise.resolve(structuredClone(answers[path])) : Promise.reject(Object.assign(new Error("Not Found"), { status: 404 }))));
});
afterEach(() => { plantSlots(); act(() => pretendAccess()); forgetCheckList(); setLanguage("en"); vi.restoreAllMocks(); });

async function open(page) {
  const user = userEvent.setup();
  render(<App />);
  await screen.findByTestId("overview");
  if (page) await user.click(within(menu()).getByRole("button", { name: new RegExp(`^${page}`) }));
  return user;
}
const menu = () => screen.getByRole("navigation");
const h1 = () => screen.findByRole("heading", { level: 1 });
const press = (keys) => { for (const key of keys) fireEvent.keyDown(document.body, { key }); };

describe("the menu", () => {
  it("has exactly eight entries, and four of them beside More on a phone", async () => {
    await open();
    expect(NAV.map((item) => item.label)).toEqual(["Home", "Family", "Devices", "Alerts", "Protection", "What happened", "Internet health", "Settings"]);
    expect(within(menu()).getAllByRole("button").map((item) => item.textContent)).toEqual([...NAV.map((item) => item.label), "More"]);
    expect(NAV.length - MORE_ITEMS.length + 1).toBe(5);
  });

  it("opens each page at its first tab, with the focus on its heading and its name in the title", async () => {
    const user = await open();
    for (const [name, heading] of [["Family", "Family"], ["Devices", "Devices"], ["Alerts", "Alerts"], ["Protection", "Am I protected?"], ["What happened", "What happened"], ["Internet health", "Internet health"], ["Settings", "Settings"]]) {
      await user.click(within(menu()).getByRole("button", { name }));
      await waitFor(async () => expect(await h1()).toHaveFocus());
      expect(await h1()).toHaveTextContent(heading);
      expect(document.title).toBe(`${name} · Home Radar`);
    }
  });

  it("goes to What happened with g then w", async () => {
    await open();
    press(["g", "w"]);
    expect(await h1()).toHaveTextContent("What happened");
    press(["?"]);
    expect(within(await screen.findByRole("dialog")).getByText("Go to What happened")).toBeInTheDocument();
  });
});

describe("the names of the longer menu", () => {
  it("lead to the tab that has the page now", () => {
    expect(resolvePlace("Live")).toEqual({ page: "Devices", tab: "map", section: "" });
    expect(resolvePlace("Privacy")).toEqual({ page: "Protection", tab: "privacy", section: "" });
    expect(resolvePlace("Traffic")).toEqual({ page: "Timeline", tab: "lookups", section: "" });
    expect(resolvePlace("Traffic", "website-check")).toEqual({ page: "Protection", tab: "protection", section: "website-check" });
    expect(resolvePlace("Devices", "map")).toEqual({ page: "Devices", tab: "map", section: "" });
    expect(resolvePlace("Settings", "always-reachable")).toEqual({ page: "Settings", tab: "", section: "always-reachable" });
    expect(resolvePlace("Protection")).toEqual({ page: "Protection", tab: "protection", section: "" });
    expect(resolvePlace("Nowhere", "x").page).toBe("Overview");
    expect(Object.values(TABS).flat().every((item) => placeLabel(resolvePlace(Object.keys(TABS).find((page) => TABS[page].includes(item)), item.tab)))).toBe(true);
  });

  it("work from a button on Home, and the tab title says where you are", async () => {
    const user = await open();
    await user.click(screen.getByRole("button", { name: "Open live map" }));
    expect(await screen.findByTestId("live-view")).toBeInTheDocument();
    expect(within(menu()).getByRole("button", { name: "Devices" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("tab", { name: "Live map" })).toHaveAttribute("aria-selected", "true");
    expect(document.title).toBe("Live map · Home Radar");
    await waitFor(async () => expect(await h1()).toHaveFocus());
  });

  it("work from the demo story, which keeps saying that it is simulated", async () => {
    const user = await open("Settings");
    await user.click(await screen.findByRole("button", { name: "Play demo story" }));
    expect(await screen.findByTestId("live-view")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Live map" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText(/Demo story · 0\/3 · simulated/)).toBeInTheDocument();
  });

  it("work from an alert, and from the help list's link into Settings", async () => {
    answers["/dashboard"].alerts = [{ id: 5, alert_key: "address-moved", device_id: null, title: "Home Radar's address changed", description: "", severity: "warn", created_at: NOW }];
    const user = await open("Alerts");
    await user.click(await screen.findByRole("button", { name: "See how to fix it" }));
    expect(await h1()).toHaveTextContent("Am I protected?");
    await user.click(within(menu()).getByRole("button", { name: "Family" }));
    await user.click(await screen.findByRole("button", { name: "See what is always reachable" }));
    await waitFor(() => expect(screen.getByRole("heading", { level: 2, name: "Always reachable" })).toHaveFocus());
  });

  it("work for the notes about an update", () => {
    expect(availableHighlights().length).toBeGreaterThan(3);
    expect(availableHighlights([{ id: "Settings" }]).every((item) => item.page === "Settings")).toBe(true);
  });
});

describe("tabs", () => {
  it("move the focus to the heading of what opened", async () => {
    const user = await open("Protection");
    await user.click(screen.getByRole("tab", { name: "Privacy" }));
    await waitFor(async () => expect(await h1()).toHaveTextContent("Who's tracking you?"));
    expect(await h1()).toHaveFocus();
    // The menu entry leads back to the first tab.
    await user.click(within(menu()).getByRole("button", { name: "Protection" }));
    await waitFor(async () => expect(await h1()).toHaveTextContent("Am I protected?"));
  });

  it("say so in one sentence where a phone that may only look can't go, and ask for nothing", async () => {
    act(() => pretendAccess({ role: "viewer", can_change: false }));
    const user = await open("What happened");
    await user.click(screen.getByRole("tab", { name: "Website lookups" }));
    expect(await screen.findByText("This device can look at Home Radar, but not at this page. Open it on a phone or computer that can change things.")).toBeInTheDocument();
    expect(screen.queryByText("ads.example")).toBeNull();
    await user.click(within(menu()).getByRole("button", { name: "Protection" }));
    await user.click(screen.getByRole("tab", { name: "Privacy" }));
    expect(await screen.findByText(/This device can look/)).toBeInTheDocument();
    expect(mocks.api.mock.calls.some(([path]) => path.startsWith("/privacy"))).toBe(false);
  });
});

describe("nothing got lost", () => {
  // Everything that was on Home and on Traffic: which entry, then which tab or line, and what is there.
  it.each([
    ["Home", null, ["Needs your attention", "How to raise your grade", "Devices on your network", "Internet activity today"]],
    ["Home", "This week and in total", ["Weekly summary", "Your impact so far", "Security checks", "Bedtime"]],
    ["What happened", "Website lookups", ["Requests by hour", "Most looked up"]],
    ["Protection", null, ["Test my protection", "Check a website", "What to block", "Always allowed websites"]],
    ["Protection", "Privacy", ["Your data"]],
  ])("%s, %s", async (page, second, headings) => {
    answers["/protection/status"] = { ...covered, level: "partial", total_devices: 2 };
    answers["/scores/household"] = { state: "graded", actions: [{ id: "enable-dns", title: "Turn on DNS filtering", detail: "", points_gain: 12, target: { screen: "dns" } }] };
    answers["/dns/categories"] = { categories: [], people: [], protection_on: true };
    answers["/impact"] = {};
    const user = await open(page);
    if (page === "Home" && second) await openLine(second);
    else if (second) await user.click(screen.getByRole("tab", { name: second }));
    for (const name of headings) expect(await screen.findByRole("heading", { name })).toBeInTheDocument();
  });

  it("keeps the Allow button beside a blocked website, and a way to check another one", async () => {
    const user = await open("What happened");
    await user.click(screen.getByRole("tab", { name: "Website lookups" }));
    expect(await screen.findByRole("button", { name: "Allow ads.example" })).toBeInTheDocument();
    expect(screen.queryByText(/KB/)).toBeNull();
    await user.click(screen.getByRole("button", { name: "Check a website" }));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Check a website" })).toHaveFocus());
  });

  it("reads the allowed list again after a website was allowed on the same page", async () => {
    answers["/dns/check?domain=ads.example&trace=1"] = { domain: "ads.example", blocked: true, overridable: true, category: "ads", protection_on: true };
    const user = await open("Protection");
    await user.type(await screen.findByLabelText("Website to check"), "ads.example");
    await user.click(screen.getByRole("button", { name: "Check" }));
    const list = () => mocks.api.mock.calls.filter(([path, options]) => path === "/dns/allow" && !options?.method).length;
    const before = list();
    mocks.api.mockImplementation((path, options) => (options?.method === "POST" ? Promise.resolve({}) : path in answers ? Promise.resolve(structuredClone(answers[path])) : Promise.reject(new Error("Not Found"))));
    await user.click(await screen.findByRole("button", { name: "Allow this website" }));
    await waitFor(() => expect(list()).toBeGreaterThan(before));
  });

  it("keeps what experts need under Advanced in Settings", async () => {
    await open("Settings");
    expect(await screen.findByRole("heading", { level: 2, name: "Messages" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 3, name: "Weekly email" })).toBeInTheDocument();
    expect(screen.queryByText("Known exploited vulnerabilities")).toBeNull();
    const line = await openLine("Advanced");
    expect(within(line).getByRole("combobox", { name: /Internet address book/ })).toBeInTheDocument();
    expect(within(line).getByRole("button", { name: "Add a name" })).toBeInTheDocument();
    expect(within(line).getByText("Known exploited vulnerabilities")).toBeInTheDocument();
  });
});

describe("Home", () => {
  it("shows the moved address as a notice instead of saying it twice", async () => {
    answers["/protection/status"] = moved;
    await open();
    const notices = await screen.findByRole("region", { name: "Worth knowing" });
    expect(within(notices).getByRole("button", { name: /Yes, I moved it/ })).toBeInTheDocument();
    expect(screen.queryByTestId("protection-banner")).toBeNull();
  });

  it("still has the banner when the notice breaks while it is drawn, or can't read its data", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    answers["/protection/status"] = moved;
    const notice = { id: "address-moved", priority: 100, live: () => ({}), Card: () => { throw new Error("broken"); } };
    plantSlots({ "home-notices": [notice] });
    const { unmount } = render(<App />);
    expect(await screen.findByTestId("protection-banner")).toHaveTextContent("address changed");
    unmount();
    plantSlots({ "home-notices": [{ ...notice, live: () => { throw new Error("broken"); }, Card: () => null }] });
    await open();
    expect(await screen.findByTestId("protection-banner")).toHaveTextContent("address changed");
  });

  it("opens the line and goes to the card when a step for the grade is behind it", async () => {
    answers["/scores/household"] = { state: "graded", actions: [{ id: "update-cisa-catalog", title: "Refresh the CISA catalog", detail: "", points_gain: 2, target: { screen: "vulnerabilities" } }] };
    answers["/vulnerabilities"] = { status: "catalog_empty", message: "", devices: [] };
    const user = await open();
    const step = await screen.findByRole("button", { name: /^Go to Security checks/ });
    expect(screen.queryByRole("heading", { name: "Security checks" })).toBeNull();
    await user.click(step);
    expect(screen.getByRole("heading", { name: "Security checks" })).toHaveFocus();
    const line = screen.getByRole("heading", { name: "This week and in total" }).closest("details");
    expect(line.open).toBe(true);
    line.open = false;
    await user.click(step);
    expect(line.open).toBe(true);
  });

  it("says on the closed line when the security check found something", async () => {
    answers["/vulnerabilities"] = { status: "ok", catalog_size: 3, devices: [{ device_id: 1, status: "catalog_matches", kev_count: 2 }, { device_id: 2, status: "no_match", kev_count: 0 }] };
    await open();
    const line = screen.getByRole("heading", { name: "This week and in total" }).closest("summary");
    await waitFor(() => expect(line).toHaveTextContent("1 device needs a look"));
  });

  it("still has the banner when the notice can't be loaded", async () => {
    plantSlots({ "home-notices": [] });
    answers["/protection/status"] = moved;
    await open();
    expect(await screen.findByTestId("protection-banner")).toHaveTextContent("address changed");
  });

  it("shows what moved to a browser that knew the older version, and to no other", async () => {
    await open();
    expect(screen.queryByTestId("check-list")).toBeNull();
    expect(wasUpdated()).toBe(false);
    screen.getByTestId("overview").remove();
    document.body.replaceChildren();
    window.localStorage.clear();
    window.localStorage.setItem("homeradar_token", "saved-sign-in"); // from before versions were remembered
    resetWhatsNewDecision();
    const user = await open();
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Got it" }));
    const card = await screen.findByTestId("check-list");
    expect(within(card).getByRole("heading", { name: "What moved" })).toBeInTheDocument();
    await user.click(within(card).getByRole("button", { name: "What happened, tab “Website lookups”" }));
    expect(await h1()).toHaveTextContent("Website lookups");
    await user.click(within(menu()).getByRole("button", { name: "Home" }));
    await user.click(within(await screen.findByTestId("check-list")).getByRole("button", { name: "Got it" }));
    expect(screen.queryByTestId("check-list")).toBeNull();
    expect(await h1()).toHaveFocus();
  });

  it("shows three action buttons at most, and what features know", async () => {
    answers["/dashboard"].features = { ask: { waiting: 2 } };
    plantSlots({ "home-actions": [1, 2, 3, 4].map((n) => ({ id: `b${n}`, order: n, Button: ({ features }) => <button>{`Do ${n} of ${features.ask.waiting}`}</button> })) });
    await open();
    await screen.findByRole("button", { name: "Do 1 of 2" });
    expect(screen.getAllByRole("button", { name: /^Do / })).toHaveLength(3);
  });
});

describe("what features add to the pages", () => {
  const bad = { order: 1, Card: () => { throw new Error("broken"); }, Section: () => { throw new Error("broken"); }, Bar: () => { throw new Error("broken"); }, Extra: () => { throw new Error("broken"); } };
  const text = (word) => () => <p>{word}</p>;

  it("shows up on every page, and a part that breaks takes nothing with it", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    answers["/dashboard"].alerts = [{ id: 5, title: "Odd", description: "", severity: "warn", created_at: NOW }];
    plantSlots({
      shell: [{ id: "bad", ...bad }, { id: "bar", order: 2, Bar: text("bar here") }],
      alerts: [{ id: "bad", ...bad, match: () => { throw new Error("broken"); } }, { id: "extra", order: 2, match: (alert) => alert.id === 5, Extra: text("extra here") }],
      family: [{ id: "bad", ...bad }, { id: "fam", order: 2, Card: text("family card here") }],
      health: [{ id: "bad", ...bad }, { id: "ok", order: 2, Card: text("health card here") }],
      history: [{ id: "bad", ...bad }, { id: "ok", order: -5, Card: text("history card here") }],
      privacy: [{ id: "bad", ...bad }, { id: "ok", order: 2, Card: text("privacy card here") }],
      settings: [{ id: "bad", ...bad, section: "email" }, { id: "ok", order: 2, section: "email", Card: text("message card here") }],
      protection: ["status", "check", "broken", "block", "allowed", "setup"].map((card, order) => ({ id: card, order, card, Section: text(`in ${card}`) })).concat({ id: "bad", ...bad, card: "status" }),
      drawer: ["overview", "activity", "rules", "security", "privacy"].map((group, order) => ({ id: group, order, group, Section: ({ device }) => <p>{`${group} of ${device.id}`}</p> })),
    });
    const user = await open();
    expect(await screen.findByText("bar here")).toBeInTheDocument();
    for (const [page, tab, word, heading] of [["Alerts", null, "extra here", "Alerts"], ["Family", null, "family card here", "Family"], ["Internet health", null, "health card here", "Internet health"], ["What happened", null, "history card here", "What happened"], ["Protection", "Privacy", "privacy card here", "Who's tracking you?"], ["Settings", null, "message card here", "Settings"]]) {
      await user.click(within(menu()).getByRole("button", { name: new RegExp(`^${page}`) }));
      if (tab) await user.click(screen.getByRole("tab", { name: tab }));
      expect(await screen.findByText(word)).toBeInTheDocument();
      expect(await h1()).toHaveTextContent(heading);
      expect(screen.getByText("bar here")).toBeInTheDocument();
    }
    await user.click(within(menu()).getByRole("button", { name: "Protection" }));
    await screen.findByText("in status");
    const order = screen.getAllByText(/^in \w+$/).map((item) => item.textContent);
    expect(order).toEqual(["in status", "in check", "in broken", "in block", "in allowed", "in setup"]);
    await user.click(within(menu()).getByRole("button", { name: "Devices" }));
    await user.click(await screen.findByRole("button", { name: /Leo's tablet/ }));
    const panel = await screen.findByRole("dialog");
    for (const group of ["overview", "activity", "rules", "security", "privacy"]) expect(await within(panel).findByText(`${group} of 1`)).toBeInTheDocument();
  });
});

describe("a person's card", () => {
  const line = (id, order, roles = ["kid"]) => ({ id, order, roles, zone: "more", title: "Bedtime", Section: ({ person }) => <p>{`${id} for ${person.name}`}</p> });
  const card = (name) => screen.findByRole("listitem", { name });

  it("is as before when the appliance says nothing about the internet and nobody added a line", async () => {
    people([{ ...leo, paused: true, paused_indefinitely: true }]);
    await open("Family");
    const leos = await card("Leo");
    expect(within(leos).getByText("Internet paused until you resume")).toBeInTheDocument();
    expect(within(leos).queryByText("More for Leo")).toBeNull();
    expect(mocks.api.mock.calls.some(([path]) => path === "/access/me")).toBe(false);
  });

  it("says once what the internet is doing right now", async () => {
    people([{ ...leo, paused: true, paused_indefinitely: true, internet_state: { code: "paused", vars: {}, until: null, then: null } }, { ...mom, internet_state: { code: "no_devices" } }]);
    await open("Family");
    const leos = await card("Leo");
    expect(within(leos).getByText("Internet is paused until you resume it.")).toBeInTheDocument();
    expect(within(leos).queryByText("Internet paused until you resume")).toBeNull();
    const moms = await card("Mom");
    expect(within(moms).getByText("No devices yet")).toBeInTheDocument();
    expect(within(moms).queryByText(/nothing to turn on/)).toBeNull();
  });

  it("leaves the page alone when a part doesn't say for whom it is, or has no title", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    plantSlots({ person: [{ ...line("nobody", 1), roles: undefined }, { ...line("nameless", 2), title: undefined }, line("fine", 3)] });
    await open("Family");
    const leos = await card("Leo");
    expect(await within(leos).findByRole("heading", { name: "More for Leo" })).toBeInTheDocument();
    expect(within(leos).getByRole("heading", { name: "Bedtime" })).toBeInTheDocument();
  });

  it("has at most four closed lines for this person's role, each drawn when it is opened", async () => {
    const front = { id: "bonus", order: 1, roles: ["kid"], zone: "front", Section: ({ person }) => <button>{`Bonus for ${person.name}`}</button> };
    plantSlots({ person: [front, line("e", 5), line("a", 1), line("b", 2), line("c", 3), line("d", 4), line("grown", 0, ["adult"])] });
    await open("Family");
    const leos = await card("Leo");
    expect(await within(leos).findByRole("button", { name: "Bonus for Leo" })).toBeInTheDocument();
    expect(within(leos).getByRole("heading", { name: "More for Leo" })).toBeInTheDocument();
    const lines = leos.querySelectorAll(".family-more details");
    expect(lines).toHaveLength(4);
    expect(within(leos).queryByText("a for Leo")).toBeNull();
    fireEvent.click(lines[0].querySelector("summary"));
    expect(await within(leos).findByText("a for Leo")).toBeInTheDocument();
    const moms = await card("Mom");
    expect(moms.querySelectorAll(".family-more details")).toHaveLength(1);
    expect(within(moms).queryByRole("button", { name: /Bonus/ })).toBeNull();
  });
});
