import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn(), getStoredToken: vi.fn(), setStoredToken: vi.fn() }));
vi.mock("../../api", () => ({ api: mocks.api, getStoredToken: mocks.getStoredToken, setStoredToken: mocks.setStoredToken }));

import { Settings } from "./Settings";
import { InfoTip } from "../../components/InfoTip";
import { GLOSSARY } from "../../lib/glossary";
import { isIpAddress, validateRows, newRow } from "./customDns";
import { openLine } from "../../test/openLine";

let settingsFixture;
let overrides;

function impl(path, options = {}) {
  for (const [match, handler] of overrides) {
    if (match === path || (match instanceof RegExp && match.test(path))) {
      const value = typeof handler === "function" ? handler(path, options) : handler;
      return value instanceof Error ? Promise.reject(value) : Promise.resolve(value);
    }
  }
  if (path === "/settings" && options.method === "PATCH") return Promise.resolve({ ...settingsFixture, ...JSON.parse(options.body) });
  if (path === "/settings") return Promise.resolve({ ...settingsFixture });
  if (path === "/health") return Promise.resolve({ status: "healthy", database: "ok", disk: { free_percent: 80 }, dns: { enabled: true }, warnings: [] });
  if (path === "/backups" && options.method === "POST") return Promise.resolve({ backup: { name: "new.db" } });
  if (path === "/backups") return Promise.resolve({ backups: [{ name: "latest.db" }] });
  if (path === "/dns/always-reachable") return Promise.resolve({ checked: "2026-12-22", groups: [] });
  if (path === "/blocklists") return Promise.resolve({ domain_count: 10, sources: [] });
  return Promise.resolve({});
}

function failure(message, extra = {}) {
  return Object.assign(new Error(message), extra);
}

async function openSettings() {
  const user = userEvent.setup();
  render(<Settings demoStory={{}} />);
  await screen.findByDisplayValue("Test Home");
  return user;
}

const patchCalls = () => mocks.api.mock.calls.filter((c) => c[0] === "/settings" && c[1]?.method === "PATCH").map((c) => JSON.parse(c[1].body));

beforeEach(() => {
  settingsFixture = { household_name: "Test Home", digest_email: "", dns_upstream: "1.1.1.1", notifications_enabled: false, custom_dns_records: '{"printer.lan": "192.168.1.20"}' };
  overrides = [];
  mocks.api.mockReset();
  mocks.api.mockImplementation(impl);
  mocks.getStoredToken.mockReturnValue("tok-123");
});
afterEach(() => vi.restoreAllMocks());

describe("InfoTip", () => {
  it("is a keyboard-operable button that reveals the definition and closes on Escape", async () => {
    const user = userEvent.setup();
    render(<InfoTip term="dns" />);
    const button = screen.getByRole("button", { name: /what is dns\?/i });
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText(GLOSSARY.dns.definition)).not.toBeVisible();
    button.focus();
    await user.keyboard("{Enter}");
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText(GLOSSARY.dns.definition)).toBeVisible();
    expect(button.getAttribute("aria-controls")).toBe(screen.getByText(GLOSSARY.dns.definition).id);
    await user.keyboard("{Escape}");
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(button).toHaveFocus();
  });

  it("renders nothing for an unknown term and defines every required word", () => {
    const { container } = render(<InfoTip term="nope" />);
    expect(container).toBeEmptyDOMElement();
    for (const term of ["dns", "upstream_dns", "blocklist", "mac", "ip", "cve", "cisa", "pairing_code", "token", "backup"]) {
      expect(GLOSSARY[term].definition.length).toBeGreaterThan(20);
    }
  });
});

describe("Settings layout", () => {
  it("has titled groups with descriptions and a section index that jumps to them", async () => {
    const user = await openSettings();
    for (const name of ["Household", "Protection", "Messages", "Phones & tablets", "This computer", "Presentation mode"]) {
      expect(screen.getByRole("heading", { level: 2, name })).toBeInTheDocument();
    }
    const index = screen.getByRole("group", { name: /jump to a section/i });
    const link = within(index).getByRole("link", { name: "This computer" });
    await user.click(link);
    expect(screen.getByRole("heading", { level: 2, name: "This computer" })).toHaveFocus();
  });

  it("labels the upstream DNS field in plain English and offers presets", async () => {
    await openSettings();
    await openLine("Advanced");
    expect(screen.getByText(/internet address book \(upstream dns\)/i)).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: /internet address book/i })).toHaveValue("1.1.1.1");
  });
});

describe("Household save", () => {
  it("clears the old message before asking for notification permission", async () => {
    const order = [];
    vi.stubGlobal("Notification", { permission: "default", requestPermission: vi.fn(async () => { order.push("permission"); return "granted"; }) });
    const user = await openSettings();
    await user.click(screen.getByRole("button", { name: /save settings/i }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    mocks.api.mockImplementation((path, options) => {
      if (options?.method === "PATCH") order.push(`patch:${screen.queryByText("Saved.") ? "stale-message" : "clean"}`);
      return impl(path, options);
    });
    await user.click(screen.getByLabelText(/browser notifications/i));
    await user.click(screen.getByRole("button", { name: /save settings/i }));
    await waitFor(() => expect(order).toContain("patch:clean"));
    expect(order[0]).toBe("permission");
    vi.unstubAllGlobals();
  });

  it("still saves when the browser's permission prompt throws", async () => {
    vi.stubGlobal("Notification", { permission: "default", requestPermission: vi.fn(() => { throw new Error("nope"); }) });
    const user = await openSettings();
    await user.click(screen.getByLabelText(/browser notifications/i));
    await user.click(screen.getByRole("button", { name: /save settings/i }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    expect(patchCalls()[0]).toEqual({ household_name: "Test Home", notifications_enabled: true });
    vi.unstubAllGlobals();
  });

  it("shows an error message when the save fails without field details", async () => {
    overrides.push(["/settings", (path, options) => (options.method === "PATCH" ? failure("Server is down") : { ...settingsFixture })]);
    const user = await openSettings();
    await user.click(screen.getByRole("button", { name: /save settings/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Server is down");
  });
});

describe("Weekly email", () => {
  it("saves just the address and confirms", async () => {
    const user = await openSettings();
    await user.type(screen.getByLabelText(/send the summary to/i), "mom@example.com");
    await user.click(screen.getByRole("button", { name: /save address and language/i }));
    expect(await screen.findByText(/weekly email will go to this address/i)).toBeInTheDocument();
    expect(patchCalls()).toEqual([{ digest_email: "mom@example.com" }]);
  });

  it("shows the server's email error next to the field", async () => {
    overrides.push(["/settings", (path, options) => (options.method === "PATCH" ? failure("Enter a valid email address.", { fields: { digest_email: "Enter a valid email address." } }) : { ...settingsFixture })]);
    const user = await openSettings();
    await user.type(screen.getByLabelText(/send the summary to/i), "bad@x");
    await user.click(screen.getByRole("button", { name: /save address and language/i }));
    expect(await screen.findByText("Enter a valid email address.")).toBeInTheDocument();
    expect(screen.getByLabelText(/send the summary to/i)).toHaveAttribute("aria-invalid", "true");
  });

  it("reports a failed send and a failed preview instead of staying silent", async () => {
    overrides.push(["/digest/send", failure("smtp refused")], ["/digest/preview", failure("boom")]);
    const user = await openSettings();
    await user.click(screen.getByRole("button", { name: /send now/i }));
    expect(await screen.findByText(/weekly email is off/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^preview$/i }));
    expect(await screen.findByText(/something went wrong/i)).toBeInTheDocument();
  });

  it("says why the email was not sent and what to try next", async () => {
    let reason = "Couldn't connect to 127.0.0.1:9";
    overrides.push(["/digest/send", () => failure(reason)]);
    const user = await openSettings();
    await user.click(screen.getByRole("button", { name: /send now/i }));
    expect(await screen.findByText("Couldn't connect to 127.0.0.1:9. Check the server address and port below.")).toBeInTheDocument();
    reason = "Login was rejected";
    await user.click(screen.getByRole("button", { name: /send now/i }));
    expect(await screen.findByText("The mail server didn't accept that username and password. Check them below.")).toBeInTheDocument();
  });

  it("previews and sends in the chosen language, and saves it with the address", async () => {
    overrides.push(["/digest/preview", { subject: "Home digest", body: "Hello", language: "en" }],
      ["/digest/preview?language=es", { subject: "Resumen", body: "Hola", language: "es" }]);
    const user = await openSettings();
    const language = screen.getByLabelText("Language of the email");
    expect(language).toHaveValue("en");
    await user.click(screen.getByRole("button", { name: /^preview$/i }));
    expect((await screen.findByText("Hello")).closest("[lang]")).toHaveAttribute("lang", "en");
    await user.selectOptions(language, "es");
    expect((await screen.findByText("Hola")).closest("[lang]")).toHaveAttribute("lang", "es");
    await user.click(screen.getByRole("button", { name: /send now/i }));
    expect(mocks.api.mock.calls.map(([path]) => path)).toContain("/digest/send?language=es");
    await user.type(screen.getByLabelText(/send the summary to/i), "mom@example.com");
    await user.click(screen.getByRole("button", { name: /save address and language/i }));
    await waitFor(() => expect(patchCalls()).toEqual([{ digest_email: "mom@example.com", digest_language: "es" }]));
  });
});

describe("Custom DNS names editor", () => {
  it("shows existing records as rows, not JSON, and saves the same JSON object format", async () => {
    const user = await openSettings();
    await openLine("Advanced");
    expect(screen.queryByRole("textbox", { name: /json/i })).toBeNull();
    expect(screen.getByDisplayValue("printer.lan")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /add a name/i }));
    const names = screen.getAllByLabelText("Name");
    const ips = screen.getAllByLabelText("IP address");
    await user.type(names[1], "NAS.home");
    await user.type(ips[1], "192.168.1.30");
    await user.click(screen.getByRole("button", { name: /save dns settings/i }));
    expect(await screen.findByText(/dns changes apply/i)).toBeInTheDocument();
    const body = patchCalls()[0];
    expect(body.dns_upstream).toBe("1.1.1.1");
    expect(JSON.parse(body.custom_dns_records)).toEqual({ "printer.lan": "192.168.1.20", "NAS.home": "192.168.1.30" });
  });

  it("shows inline errors and does not save invalid rows", async () => {
    const user = await openSettings();
    await openLine("Advanced");
    await user.click(screen.getByRole("button", { name: /add a name/i }));
    await user.type(screen.getAllByLabelText("Name")[1], "tv");
    await user.type(screen.getAllByLabelText("IP address")[1], "999.1.1.1");
    await user.click(screen.getByRole("button", { name: /save dns settings/i }));
    expect(await screen.findByText(/doesn't look like an ip address/i)).toBeInTheDocument();
    expect(screen.getAllByLabelText("IP address")[1]).toHaveAttribute("aria-invalid", "true");
    expect(patchCalls()).toEqual([]);
  });

  it("removes a row", async () => {
    const user = await openSettings();
    await openLine("Advanced");
    await user.click(screen.getByRole("button", { name: /remove name printer\.lan/i }));
    await user.click(screen.getByRole("button", { name: /save dns settings/i }));
    await screen.findByText(/dns changes apply/i);
    expect(JSON.parse(patchCalls()[0].custom_dns_records)).toEqual({});
  });

  it("validates names, IPs and duplicates", () => {
    expect(isIpAddress("192.168.1.1")).toBe(true);
    expect(isIpAddress("fe80::1")).toBe(true);
    expect(isIpAddress("256.1.1.1")).toBe(false);
    expect(isIpAddress("hello")).toBe(false);
    const rows = [newRow("a.lan", "10.0.0.1"), newRow("A.lan", "10.0.0.2"), newRow("bad name", "10.0.0.3"), newRow("", ""), newRow("", "10.0.0.4")];
    const { errors, json } = validateRows(rows);
    expect(errors[rows[1].id].name).toMatch(/already listed/);
    expect(errors[rows[2].id].name).toMatch(/no spaces/);
    expect(errors[rows[3].id]).toBeUndefined();
    expect(errors[rows[4].id].name).toMatch(/enter a name/i);
    expect(JSON.parse(json)).toEqual({ "a.lan": "10.0.0.1" });
  });
});

describe("Protection", () => {
  it("shows no blocklist error notice until an update fails", async () => {
    overrides.push(["/blocklists/update", failure("urlopen error")]);
    const user = await openSettings();
    expect(document.querySelector(".notice")).toBeNull();
    await user.click(screen.getByRole("button", { name: /update now/i }));
    expect(await screen.findByText(/couldn't update just now/i)).toBeInTheDocument();
  });

  it("tells the user when the vulnerability search fails", async () => {
    overrides.push([/^\/threat-intel\/cisa-kev\?/, failure("down")]);
    const user = await openSettings();
    await openLine("Advanced");
    await user.click(screen.getByRole("button", { name: /^search$/i }));
    expect(await screen.findByText(/couldn't search the list/i)).toBeInTheDocument();
  });
});

describe("Phones and tablets", () => {
  it("only signs phones out after confirmation, and Cancel changes nothing", async () => {
    const user = await openSettings();
    await user.click(screen.getByRole("button", { name: /^sign out every phone$/i }));
    await user.click(screen.getByRole("button", { name: /cancel/i }));
    expect(mocks.api.mock.calls.some((c) => c[0] === "/pair/regenerate")).toBe(false);
    await user.click(screen.getByRole("button", { name: /^sign out every phone$/i }));
    overrides.push(["/pair/regenerate", { token: "t2" }]);
    await user.click(screen.getByRole("button", { name: /yes, sign them all out/i }));
    expect(await screen.findByText(/every other phone is signed out/i)).toBeInTheDocument();
    expect(mocks.setStoredToken).toHaveBeenCalledWith("t2");
  });

  it("shows an error if signing out fails and keeps the confirmation open to retry", async () => {
    overrides.push(["/pair/regenerate", failure("")]);
    const user = await openSettings();
    await user.click(screen.getByRole("button", { name: /^sign out every phone$/i }));
    await user.click(screen.getByRole("button", { name: /yes, sign them all out/i }));
    expect(await screen.findByText(/nothing was changed/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /yes, sign them all out/i })).toBeEnabled();
  });

  it("shows this appliance's address beside the pairing code", async () => {
    overrides.push(["/pair/start", { code: "123456", expires_in: 600, address: "192.168.1.20:8000" }]);
    const user = await openSettings();
    await user.click(screen.getByRole("button", { name: /generate pairing code/i }));
    expect(await screen.findByText("192.168.1.20:8000")).toBeInTheDocument();
  });

  it.each([
    [{ address: null, local_only: true }, /only answers on this computer/i],
    [{ address: null, local_only: false }, /can't tell its own address/i],
  ])("says so when it knows no address a phone could use: %o", async (answer, text) => {
    overrides.push(["/pair/start", { code: "123456", expires_in: 600, ...answer }]);
    const user = await openSettings();
    await user.click(screen.getByRole("button", { name: /generate pairing code/i }));
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.queryByText(/the phone must show this address/i)).toBeNull();
  });

  it("moves focus to the pairing code that takes the button's place", async () => {
    const user = await openSettings();
    mocks.api.mockImplementation((path) => (path === "/pair/start" ? Promise.resolve({ code: "482915", expires_in: 600 }) : Promise.resolve({})));
    await user.click(screen.getByRole("button", { name: "Generate pairing code" }));
    await waitFor(() => expect(document.activeElement).toHaveTextContent("482915"));
  });

  it("shows an error when a pairing code can't be made", async () => {
    overrides.push(["/pair/start", failure("offline")]);
    const user = await openSettings();
    await user.click(screen.getByRole("button", { name: /generate pairing code/i }));
    expect(await screen.findByText("offline")).toBeInTheDocument();
  });
});

describe("Backups", () => {
  it("shows progress and success when creating a backup, and an error when it fails", async () => {
    let release;
    overrides.push(["/backups", (path, options) => (options.method === "POST" ? new Promise((resolve) => { release = resolve; }) : { backups: [{ name: "latest.db" }] })]);
    const user = await openSettings();
    await user.click(screen.getByRole("button", { name: /create backup/i }));
    expect(await screen.findByRole("button", { name: /creating backup/i })).toBeDisabled();
    release({ backup: { name: "new.db" } });
    expect(await screen.findByText(/backup saved: new\.db/i)).toBeInTheDocument();

    overrides.unshift(["/backups", (path, options) => (options.method === "POST" ? failure("disk full") : { backups: [] })]);
    await user.click(screen.getByRole("button", { name: /create backup/i }));
    expect(await screen.findByText(/couldn't make a backup/i)).toBeInTheDocument();
  });

  it("downloads the latest backup with the auth header and saves a blob", async () => {
    const fetchMock = vi.fn(async () => ({ ok: true, status: 200, blob: async () => new Blob(["data"]) }));
    vi.stubGlobal("fetch", fetchMock);
    URL.createObjectURL = vi.fn(() => "blob:fake");
    URL.revokeObjectURL = vi.fn();
    const clicked = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function click() { clicked.push(this.download); });
    const user = await openSettings();
    await screen.findByRole("button", { name: /download latest/i });
    await user.click(screen.getByRole("button", { name: /download latest/i }));
    expect(await screen.findByText(/downloaded latest\.db/i)).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/backups/latest.db", expect.objectContaining({ headers: { "X-HomeRadar-Token": "tok-123" } }));
    expect(clicked).toEqual(["latest.db"]);
    vi.unstubAllGlobals();
  });

  it("explains a failed download", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: false, status: 401, blob: async () => new Blob([]) })));
    const user = await openSettings();
    await screen.findByRole("button", { name: /download latest/i });
    await user.click(screen.getByRole("button", { name: /download latest/i }));
    expect(await screen.findByText(/couldn't download the backup/i)).toBeInTheDocument();
    vi.unstubAllGlobals();
  });
});

describe("Review fixes", () => {
  it("keeps unsaved typing in one form when another form saves", async () => {
    const user = await openSettings();
    const name = screen.getByLabelText(/household name/i);
    await user.clear(name);
    await user.type(name, "Unsaved Name");
    await user.type(screen.getByLabelText(/send the summary to/i), "a@b.co");
    await user.click(screen.getByRole("button", { name: /save address and language/i }));
    await screen.findByText(/weekly email will go to this address/i);
    expect(screen.getByLabelText(/household name/i)).toHaveValue("Unsaved Name");
  });

  it("moves keyboard focus into the sign-out confirmation and back out on Cancel", async () => {
    const user = await openSettings();
    await user.click(screen.getByRole("button", { name: /^sign out every phone$/i }));
    expect(screen.getByRole("button", { name: /cancel/i })).toHaveFocus();
    await user.click(screen.getByRole("button", { name: /cancel/i }));
    expect(screen.getByRole("button", { name: /^sign out every phone$/i })).toHaveFocus();
  });

  it("names the upstream DNS select without the help buttons' text", async () => {
    await openSettings();
    await openLine("Advanced");
    expect(screen.getByRole("combobox", { name: "Internet address book (upstream DNS)" })).toBeInTheDocument();
  });
});
