import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api", () => ({ api: vi.fn() }));
import { api } from "../api";
import { Family } from "./Family";
import { setLanguage } from "../lib/i18n";

const DEVICES = [
  { id: 1, display_name: "Mia's tablet", hostname: "tablet", ip: "192.168.1.10" },
  { id: 2, display_name: "Game console", hostname: "console", ip: "192.168.1.11" },
  { id: 3, display_name: "Living room TV", hostname: "tv", ip: "192.168.1.12" },
];
const person = (over = {}) => ({
  id: 1, name: "Mia", emoji: "👧", color: null, role: "kid", device_ids: [1],
  paused: false, paused_until: null, paused_indefinitely: false,
  schedule: { school_start: "21:00", school_end: "07:00", weekend_start: null, weekend_end: null },
  ...over,
});

// Routes the mocked api() by method + path and records every write.
function mockApi(people, handlers = {}) {
  const calls = [];
  api.mockImplementation(async (path, options = {}) => {
    const method = options.method || "GET";
    const body = options.body ? JSON.parse(options.body) : undefined;
    if (method !== "GET") calls.push({ method, path, body });
    const handler = handlers[`${method} ${path}`];
    if (handler) return handler(body);
    if (method === "GET" && path === "/people") return people;
    if (method === "GET" && path === "/devices") return DEVICES;
    return person();
  });
  return calls;
}

beforeEach(() => { api.mockReset(); setLanguage("en"); });
afterEach(() => setLanguage("en"));

describe("Family page", () => {
  it("lists people with avatar, role, devices, bedtime and paused state", async () => {
    mockApi([person(), person({ id: 2, name: "Leo", emoji: null, role: "teen", device_ids: [], paused: true, paused_indefinitely: true, schedule: {} })]);
    render(<Family />);
    const mia = await screen.findByRole("listitem", { name: "Mia" });
    expect(within(mia).getByText("👧")).toBeInTheDocument();
    expect(within(mia).getByText("Kid")).toBeInTheDocument();
    expect(within(mia).getByText("Mia's tablet")).toBeInTheDocument();
    expect(within(mia).getByText(/^School nights, 9:00\sPM to 7:00\sAM$/)).toBeInTheDocument();
    expect(within(mia).getByRole("button", { name: "Pause internet" })).toBeInTheDocument();
    const leo = screen.getByRole("listitem", { name: "Leo" });
    expect(within(leo).getByText("Teen")).toBeInTheDocument();
    expect(within(leo).getByText("No devices yet")).toBeInTheDocument();
    expect(within(leo).getByRole("status")).toHaveTextContent("Internet paused until you resume");
    expect(within(leo).getByRole("button", { name: "Resume internet" })).toBeInTheDocument();
  });

  it("shows an empty state, and an error state with retry", async () => {
    mockApi([]);
    const { unmount } = render(<Family />);
    expect(await screen.findByText("No one here yet")).toBeInTheDocument();
    unmount();
    api.mockReset();
    api.mockRejectedValue(new Error("boom"));
    render(<Family />);
    expect(await screen.findByText("Couldn't load your family")).toBeInTheDocument();
    mockApi([person()]);
    await userEvent.setup().click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("listitem", { name: "Mia" })).toBeInTheDocument();
  });

  it("shows the end of a pause in the household's time, whatever clock the browser has", async () => {
    // The same instant, written by homes in three time zones.
    mockApi([
      person({ id: 1, name: "Mia", paused: true, paused_until: "2030-01-01T21:30:00-05:00" }),
      person({ id: 2, name: "Leo", paused: true, paused_until: "2030-01-02T02:30:00+00:00" }),
      person({ id: 3, name: "Ana", paused: true, paused_until: "2030-01-02T08:00:00+05:30" }),
      person({ id: 4, name: "Sam", paused: true, paused_indefinitely: true }),
    ]);
    render(<Family />);
    const badge = async (name) => within(await screen.findByRole("listitem", { name })).getByRole("status").textContent.replace(/\u00a0/g, " ");
    expect(await badge("Mia")).toBe("Internet paused until 9:30 PM");
    expect(await badge("Leo")).toBe("Internet paused until 2:30 AM");
    expect(await badge("Ana")).toBe("Internet paused until 8:00 AM");
    expect(await badge("Sam")).toBe("Internet paused until you resume");
  });

  it("offers the four pause lengths and sends the chosen one, then resumes", async () => {
    const user = userEvent.setup();
    const calls = mockApi([person()], {
      "POST /people/1/pause": () => person({ paused: true, paused_until: "2030-01-01T20:30:00+00:00" }),
      "DELETE /people/1/pause": () => person(),
    });
    render(<Family />);
    const mia = await screen.findByRole("listitem", { name: "Mia" });
    await user.click(within(mia).getByRole("button", { name: "Pause internet" }));
    const options = within(mia).getByRole("group", { name: "Pause internet for Mia" });
    expect(within(options).getAllByRole("button").map((b) => b.textContent)).toEqual(["15 minutes", "1 hour", "Until tomorrow", "Until I resume"]);
    await user.click(within(options).getByRole("button", { name: "1 hour" }));
    expect(calls).toEqual([{ method: "POST", path: "/people/1/pause", body: { duration: "1h" } }]);
    expect(await within(mia).findByRole("status")).toHaveTextContent(/Internet paused until/);
    await user.click(within(mia).getByRole("button", { name: "Resume internet" }));
    await waitFor(() => expect(within(mia).queryByRole("status")).toBeNull());
    expect(calls[1]).toEqual({ method: "DELETE", path: "/people/1/pause", body: undefined });
  });

  it("adds a person with devices and bedtimes", async () => {
    const user = userEvent.setup();
    const calls = mockApi([], { "POST /people": (body) => person({ id: 7, ...body, device_ids: [], schedule: {} }) });
    render(<Family />);
    await user.click(await screen.findByRole("button", { name: "Add a person" }));
    const form = screen.getByRole("form", { name: "Add a person" });
    await user.type(within(form).getByLabelText("Name"), "  Sam ");
    await user.selectOptions(within(form).getByLabelText("Role"), "teen");
    await user.click(within(form).getByRole("button", { name: "Use ⭐" }));
    await user.click(within(form).getByLabelText(/Game console/));
    await user.click(within(form).getByLabelText(/Living room TV/));
    await user.type(within(form).getByLabelText("Weekend bedtime"), "22:30");
    await user.type(within(form).getByLabelText("Weekend wake-up"), "08:00");
    await user.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("form")).toBeNull());
    expect(calls).toEqual([
      { method: "POST", path: "/people", body: { name: "Sam", emoji: "⭐", role: "teen" } },
      { method: "PUT", path: "/people/7/devices", body: { device_ids: [2, 3] } },
      { method: "PUT", path: "/people/7/schedule", body: { school_start: null, school_end: null, weekend_start: "22:30", weekend_end: "08:00" } },
    ]);
  });

  it("edits a person, prefilled, and reports a server error without closing", async () => {
    const user = userEvent.setup();
    const conflict = Object.assign(new Error("Someone with that name already exists"), { status: 409 });
    let fail = true;
    const calls = mockApi([person(), person({ id: 2, name: "Leo", device_ids: [2], schedule: {} })], {
      "PATCH /people/1": () => { if (fail) throw conflict; return person({ name: "Leo2" }); },
    });
    render(<Family />);
    const mia = await screen.findByRole("listitem", { name: "Mia" });
    await user.click(within(mia).getByRole("button", { name: "Edit" }));
    const form = screen.getByRole("form", { name: "Edit Mia" });
    expect(within(form).getByLabelText("Name")).toHaveValue("Mia");
    expect(within(form).getByLabelText(/Mia's tablet/)).toBeChecked();
    expect(within(form).getByLabelText(/Game console/)).not.toBeChecked();
    expect(within(form).getByText("Now with Leo")).toBeInTheDocument();
    expect(within(form).getByLabelText("School night bedtime")).toHaveValue("21:00");
    await user.clear(within(form).getByLabelText("Name"));
    await user.type(within(form).getByLabelText("Name"), "Leo");
    await user.click(within(form).getByRole("button", { name: "Save" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent("Someone with that name already exists");
    expect(calls).toHaveLength(1);
    fail = false;
    await user.type(within(form).getByLabelText("Name"), "2");
    await user.click(within(form).getByLabelText(/Mia's tablet/));
    await user.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("form")).toBeNull());
    expect(calls.slice(1)).toEqual([
      { method: "PATCH", path: "/people/1", body: { name: "Leo2", emoji: "👧", role: "kid" } },
      { method: "PUT", path: "/people/1/devices", body: { device_ids: [] } },
      { method: "PUT", path: "/people/1/schedule", body: { school_start: "21:00", school_end: "07:00", weekend_start: null, weekend_end: null } },
    ]);
  });

  it("refuses half a bedtime without calling the server", async () => {
    const user = userEvent.setup();
    const calls = mockApi([]);
    render(<Family />);
    await user.click(await screen.findByRole("button", { name: "Add a person" }));
    await user.type(screen.getByLabelText("Name"), "Sam");
    await user.type(screen.getByLabelText("School night bedtime"), "21:00");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Set both a bedtime and a wake-up time");
    expect(calls).toEqual([]);
  });

  it("starts from an empty home with one clear way in, and gives the keyboard back", async () => {
    const user = userEvent.setup();
    mockApi([]);
    render(<Family />);
    const add = await screen.findByRole("button", { name: "Add a person" });
    expect(screen.getAllByRole("listitem")).toHaveLength(3);
    await user.click(add);
    expect(screen.getByLabelText("Name")).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("button", { name: "Add a person" })).toHaveFocus();
  });

  it("closes the pause choices and the remove question with Escape, back to where they opened", async () => {
    const user = userEvent.setup();
    mockApi([person()]);
    render(<Family />);
    const mia = await screen.findByRole("listitem", { name: "Mia" });
    const pause = within(mia).getByRole("button", { name: "Pause internet" });
    await user.click(pause);
    await user.tab();
    await user.keyboard("{Escape}");
    expect(within(mia).queryByRole("group")).toBeNull();
    expect(pause).toHaveFocus();
    await user.click(within(mia).getByRole("button", { name: "Remove" }));
    await user.keyboard("{Escape}");
    expect(within(mia).queryByRole("alertdialog")).toBeNull();
    expect(within(mia).getByRole("button", { name: "Remove" })).toHaveFocus();
    await user.click(within(mia).getByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(within(screen.getByRole("listitem", { name: "Mia" })).getByRole("button", { name: "Edit" })).toHaveFocus();
  });

  it("deletes a person only after confirming", async () => {
    const user = userEvent.setup();
    const calls = mockApi([person()], { "DELETE /people/1": () => ({ deleted: true, unassigned_device_ids: [1] }) });
    render(<Family />);
    const mia = await screen.findByRole("listitem", { name: "Mia" });
    await user.click(within(mia).getByRole("button", { name: "Remove" }));
    await user.click(within(mia).getByRole("button", { name: "Keep" }));
    expect(calls).toEqual([]);
    await user.click(within(mia).getByRole("button", { name: "Remove" }));
    await user.click(within(mia).getByRole("button", { name: "Yes, remove" }));
    await waitFor(() => expect(screen.queryByRole("listitem", { name: "Mia" })).toBeNull());
    expect(calls).toEqual([{ method: "DELETE", path: "/people/1", body: undefined }]);
  });

  it("renders in Spanish", async () => {
    setLanguage("es");
    mockApi([person({ paused: true, paused_indefinitely: true })]);
    render(<Family />);
    const mia = await screen.findByRole("listitem", { name: "Mia" });
    expect(within(mia).getByText("Niño o niña")).toBeInTheDocument();
    expect(within(mia).getByRole("button", { name: "Reanudar internet" })).toBeInTheDocument();
    expect(within(mia).getByRole("status")).toHaveTextContent("Internet en pausa hasta que lo reanudes");
  });

  it("names a device nobody has named the way the other pages do, in the reader's language", async () => {
    setLanguage("es");
    const unnamed = { id: 9, display_name: "Unknown device", custom_name: null, hostname: null, mac_randomized: true, device_type: "unknown", ip: "192.168.1.19" };
    mockApi([person({ device_ids: [9] })], { "GET /devices": () => [unnamed] });
    render(<Family />);
    const mia = await screen.findByRole("listitem", { name: "Mia" });
    expect(within(mia).getByText("Dispositivo (dirección privada)")).toBeInTheDocument();
    expect(screen.queryByText("Unknown device")).toBeNull();
  });
});
