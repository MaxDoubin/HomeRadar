import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api, getStoredToken: () => "tok", tokenReady: async () => "tok" }));

import { Privacy } from "./Privacy";

const connections = { connections: [
  { id: "blocklist", name: "Blocklist download", kind: "blocklist_download", destination: "big.oisd.nl", purpose: "Keeps the ad list fresh.", enabled: true, last_used_at: null, data_sent: "Nothing about you.", how_to_disable: "Set HOMERADAR_BLOCKLIST_URLS to empty." },
  { id: "email", name: "Email digest", kind: "email", destination: null, purpose: "Weekly summary email.", enabled: false, last_used_at: null, data_sent: "The summary text.", how_to_disable: "Clear the SMTP host." },
], summary: { total: 2, enabled: 1, disabled: 1, text: "Home Radar talks to 1 outside place." }, never_sent: ["Your browsing history", "Names of your devices"] };
const retention = { traffic_days: 30, alert_days: 180, health_days: 14, bounds: { traffic_days: { min: 1, max: 365 }, alert_days: { min: 7, max: 730 }, health_days: { min: 1, max: 90 } }, defaults: { traffic_days: 30, alert_days: 180, health_days: 14 } };

let handlers;
function setup(extra = {}) {
  handlers = {
    "GET /privacy/report?hours=24": { totals: {}, top_companies: [], devices: [] },
    "GET /privacy/connections": connections,
    "GET /privacy/retention": retention,
    ...extra,
  };
  mocks.api.mockImplementation(async (path, options = {}) => {
    const key = `${options.method || "GET"} ${path}`;
    const value = handlers[key];
    if (value instanceof Error) throw value;
    if (typeof value === "function") return value(options);
    if (value === undefined) throw new Error(`unmocked ${key}`);
    return value;
  });
}
beforeEach(() => { mocks.api.mockReset(); });

describe("Privacy - Your data", () => {
  it("lists connections, never-sent items and keeps the tracker report", async () => {
    setup();
    render(<Privacy />);
    expect(await screen.findByRole("heading", { name: "Your data" })).toBeInTheDocument();
    expect(await screen.findByText("Blocklist download")).toBeInTheDocument();
    expect(screen.getByText("Home Radar talks to 1 outside place.")).toBeInTheDocument();
    expect(screen.getByText("In use")).toBeInTheDocument();
    // What is off waits in a closed section at the end, with no "how to turn it off".
    const idle = screen.getByText("Not in use (1)").closest("details");
    expect(idle).not.toHaveAttribute("open");
    expect(within(idle).getByText("Email digest")).toBeInTheDocument();
    expect(within(idle).getByText("Off")).toBeInTheDocument();
    expect(within(idle).queryByText("How to turn it off")).toBeNull();
    expect(screen.getByText("Set HOMERADAR_BLOCKLIST_URLS to empty.")).toBeInTheDocument();
    expect(screen.getByText("Your browsing history")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Who's tracking you?" })).toBeInTheDocument();
  });

  it("says a list that is not updated still works, and shows one entry with all its addresses", async () => {
    setup({ "GET /privacy/connections": { ...connections, connections: [{ id: "category-threat", name: "Malware & phishing list", kind: "category_download", state: "downloaded", enabled: false,
      destination: "one.example/a", destinations: ["one.example/a", "two.example/b"], purpose: "Downloads a public list.", data_sent: "Nothing about you.", how_to_disable: "Set X.", last_used_at: "2026-07-01T00:00:00+00:00" }] } });
    render(<Privacy />);
    const row = (await screen.findByText("Malware & phishing list")).closest("li");
    expect(within(row).getByText("Downloaded, not updating")).toBeInTheDocument();
    expect(within(row).getByText("The list you have keeps working.")).toBeInTheDocument();
    expect(within(row).getByText("one.example/a")).toBeInTheDocument();
    expect(within(row).getByText("two.example/b")).toBeInTheDocument();
    expect(within(row).queryByText("Off")).toBeNull();
    expect(screen.queryByText(/Not in use/)).toBeNull();
  });

  it("validates and saves retention with feedback", async () => {
    const patch = vi.fn((options) => ({ ...retention, ...JSON.parse(options.body) }));
    setup({ "PATCH /privacy/retention": patch });
    render(<Privacy />);
    const traffic = await screen.findByLabelText("Website lookups");
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    await userEvent.clear(traffic);
    await userEvent.type(traffic, "999");
    expect(screen.getByText(/whole number of days from 1 to 365/)).toBeInTheDocument();
    expect(save).toBeDisabled();
    await userEvent.clear(traffic);
    await userEvent.type(traffic, "60");
    await userEvent.click(save);
    expect(await screen.findByText(/Saved\./)).toBeInTheDocument();
    expect(JSON.parse(patch.mock.calls[0][0].body)).toEqual({ traffic_days: 60, alert_days: 180, health_days: 14 });
  });

  it("shows an error when saving retention fails", async () => {
    setup({ "PATCH /privacy/retention": new Error("Server said no") });
    render(<Privacy />);
    const health = await screen.findByLabelText("Internet checks", { selector: "input" });
    await userEvent.clear(health);
    await userEvent.type(health, "20");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/Couldn't save: Server said no/)).toBeInTheDocument();
  });

  it("downloads the JSON export", async () => {
    setup();
    const blob = new Blob(["{}"]);
    global.fetch = vi.fn().mockResolvedValue({ ok: true, blob: async () => blob });
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<Privacy />);
    await userEvent.click(await screen.findByRole("button", { name: "Download as JSON" }));
    expect(await screen.findByText("Downloaded homeradar-export.json.")).toBeInTheDocument();
    expect(global.fetch.mock.calls[0][0]).toBe("/privacy/export?format=json");
    expect(global.fetch.mock.calls[0][1].headers["X-HomeRadar-Token"]).toBe("tok");
  });

  it("deletes history only after a two-step confirmation", async () => {
    const request = vi.fn(() => ({ confirmation_token: "tok1", expires_at: "x", scope: ["alerts", "traffic"], will_delete: { traffic_logs: 1200, alerts: 3 }, older_backups: 4 }));
    const confirm = vi.fn(() => ({ deleted: { traffic_logs: 1200, alerts: 3 }, scope: ["alerts", "traffic"], erased_from_disk: true, backups_deleted: 4 }));
    setup({ "POST /privacy/delete-history/request": request, "POST /privacy/delete-history": confirm });
    render(<Privacy />);
    const review = await screen.findByRole("button", { name: "Review what will be deleted" });
    expect(review).toBeDisabled();
    await userEvent.click(screen.getByLabelText(/^Website lookups/, { selector: "input[type=checkbox]" }));
    await userEvent.click(screen.getByLabelText(/^Alerts/, { selector: "input[type=checkbox]" }));
    await userEvent.click(review);
    expect(await screen.findByText("Delete this history for good?")).toBeInTheDocument();
    expect(screen.getByText(/1,200/)).toBeInTheDocument();
    expect(confirm).not.toHaveBeenCalled();
    expect(screen.getByText(/^4 backups on this computer still hold this history/)).toBeInTheDocument();
    expect(screen.getByLabelText(/^Also delete older backups/)).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Delete permanently" }));
    expect(await screen.findByText(/Deleted 1,203 items|Deleted 1203 items/)).toBeInTheDocument();
    // The confirmation is gone; the keyboard stays with the choices instead of the page top.
    expect(screen.getByRole("group", { name: "What should be deleted?" })).toHaveFocus();
    expect(JSON.parse(confirm.mock.calls[0][0].body)).toEqual({ confirmation_token: "tok1", scope: ["alerts", "traffic"], delete_backups: true });
  });

  it("says so when old backups or traces on the disk could not be removed", async () => {
    const request = vi.fn(() => ({ confirmation_token: "tok1", scope: ["health"], will_delete: { health_samples: 5 }, older_backups: 1 }));
    const confirm = vi.fn(() => ({ deleted: { health_samples: 5 }, erased_from_disk: false, backups_deleted: null }));
    setup({ "POST /privacy/delete-history/request": request, "POST /privacy/delete-history": confirm });
    render(<Privacy />);
    await userEvent.click(await screen.findByLabelText(/^Internet checks/, { selector: "input[type=checkbox]" }));
    await userEvent.click(screen.getByRole("button", { name: "Review what will be deleted" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete permanently" }));
    expect(await screen.findByText(/older backups could not be replaced.*traces may stay on the disk/)).toBeInTheDocument();
  });

  it("names every kind of history in plain words and leaves out the empty ones", async () => {
    setup({ "POST /privacy/delete-history/request": () => ({ confirmation_token: "t", scope: ["traffic"], will_delete: { traffic_logs: 5, seen_domains: 7, device_habits: 2, habit_flagged_hours: 0 } }) });
    render(<Privacy />);
    await userEvent.click(await screen.findByLabelText(/^Website lookups/, { selector: "input[type=checkbox]" }));
    await userEvent.click(screen.getByRole("button", { name: "Review what will be deleted" }));
    expect(await screen.findByText(/remembered website names/)).toBeInTheDocument();
    expect(screen.getByText(/learned habits/)).toBeInTheDocument();
    expect(screen.queryByText(/unusual hours|habit_flagged_hours|seen_domains/)).toBeNull();
  });

  it("cancel keeps history, and an expired token shows a clear error", async () => {
    const request = vi.fn(() => ({ confirmation_token: "tok1", expires_at: "x", scope: ["health"], will_delete: { health_samples: 5 } }));
    const expired = Object.assign(new Error("expired"), { status: 400 });
    setup({ "POST /privacy/delete-history/request": request, "POST /privacy/delete-history": expired });
    render(<Privacy />);
    await userEvent.click(await screen.findByLabelText(/^Internet checks/, { selector: "input[type=checkbox]" }));
    await userEvent.click(screen.getByRole("button", { name: "Review what will be deleted" }));
    await userEvent.click(await screen.findByRole("button", { name: "Keep my history" }));
    expect(await screen.findByText("Nothing was deleted.")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "What should be deleted?" })).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Review what will be deleted" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete permanently" }));
    await waitFor(() => expect(screen.getByText(/confirmation expired/)).toBeInTheDocument());
  });
});
