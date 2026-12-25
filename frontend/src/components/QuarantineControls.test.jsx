import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api", () => ({ api: vi.fn() }));
import { api } from "../api";
import { QuarantineControls, formatRemaining } from "./QuarantineControls";
import { setLanguage } from "../lib/i18n";
import es from "../i18n/es/quarantine";

// The real GET /settings/quarantine shape (backend/quarantine.py get_settings).
const settings = (mode) => ({ mode, modes: ["off", "block", "guest_limited"], activated_at: null, explanation: "Quarantine is off by default…" });
const HOLD = /Hold new devices until I approve them/;
const REVIEW = /Let them online, and ask me to review/;
const waiting = { id: 7, mac: "aa:bb:cc:dd:ee:ff", ip: "192.168.1.50", hostname: "new-phone", vendor: "Acme", status: "waiting", guest_pass_remaining_seconds: null };
const onPass = { id: 8, mac: "11:22:33:44:55:66", ip: "192.168.1.51", hostname: "guest-laptop", vendor: null, status: "guest_pass", guest_pass_remaining_seconds: 5400 };

let routes;
beforeEach(() => {
  api.mockReset();
  routes = { "GET /settings/quarantine": settings("block"), "GET /quarantine/devices": [waiting, onPass] };
  api.mockImplementation(async (path, options = {}) => {
    const key = `${options.method || "GET"} ${path}`;
    const handler = routes[key];
    if (!handler) throw Object.assign(new Error("Not Found"), { status: 404 });
    return typeof handler === "function" ? handler(path, options) : handler;
  });
});
afterEach(() => setLanguage("en"));
const calls = (key) => api.mock.calls.filter(([p, o]) => `${o?.method || "GET"} ${p}` === key);
const row = (name) => screen.getByRole("group", { name: `Actions for ${name}` });

describe("QuarantineControls", () => {
  it("shows the mode in plain words, what to know first, and the waiting devices", async () => {
    render(<QuarantineControls />);
    expect(await screen.findByText("new-phone")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: HOLD })).toBeChecked();
    expect(screen.getByRole("radio", { name: HOLD })).toHaveAccessibleDescription("A new device can't open websites until you approve it or give it a guest pass.");
    expect(screen.getByText(/only works for devices that use Home Radar for lookups/)).toBeInTheDocument();
    expect(screen.getByText("Online with a guest pass: 1 h 30 min left")).toBeInTheDocument();
    // The server's own explanation is jargon ("quarantine", "appliance"); it is not shown.
    expect(screen.queryByText(/Quarantine is off by default/)).toBeNull();
    expect(document.body.textContent).not.toMatch(/quarantine/i);
  });

  it("calls an unnamed device what Devices calls it, in the reader's language", async () => {
    const unnamed = { ...waiting, hostname: null, custom_name: null, vendor: "Espressif Inc.", vendor_name: "Espressif", device_type: "iot_device", display_name: "Espressif smart device" };
    const hidden = { ...onPass, hostname: null, custom_name: null, device_type: "phone", display_name: "Phone (private address)", uses_private_address: true };
    routes["GET /quarantine/devices"] = [unnamed, hidden];
    const { unmount } = render(<QuarantineControls />);
    expect(await screen.findByText("Espressif smart device")).toBeInTheDocument();
    expect(screen.getByText("Phone (private address)")).toBeInTheDocument();
    expect(screen.queryByText(/Espressif Inc/)).toBeNull();
    unmount();
    setLanguage("es");
    render(<QuarantineControls />);
    expect(await screen.findByText("Dispositivo inteligente Espressif")).toBeInTheDocument();
    expect(screen.getByText("Teléfono (dirección privada)")).toBeInTheDocument();
  });

  it("ignores a mode it has no words for instead of showing a raw value", async () => {
    routes["GET /settings/quarantine"] = { ...settings("off"), modes: ["off", "block", "guest_limited", "future_mode"] };
    render(<QuarantineControls />);
    await screen.findByText("new-phone");
    expect(screen.getAllByRole("radio")).toHaveLength(3);
    expect(screen.queryByText("future_mode")).toBeNull();
  });

  it("names a phone that hides its address by its type, in the reader's language", async () => {
    setLanguage("es");
    routes["GET /quarantine/devices"] = [{ ...waiting, hostname: null, vendor: "Private / randomized MAC", device_type: "phone" }];
    render(<QuarantineControls />);
    expect(await screen.findByText("Teléfono (dirección privada)")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/randomized/);
  });

  it("changes the mode with PUT", async () => {
    routes["PUT /settings/quarantine"] = settings("guest_limited");
    render(<QuarantineControls />);
    await screen.findByText("new-phone");
    await userEvent.click(screen.getByRole("radio", { name: REVIEW }));
    await waitFor(() => expect(calls("PUT /settings/quarantine")).toHaveLength(1));
    expect(JSON.parse(calls("PUT /settings/quarantine")[0][1].body)).toEqual({ mode: "guest_limited" });
    await waitFor(() => expect(screen.getByRole("radio", { name: REVIEW })).toBeChecked());
  });

  it("approves and blocks through the authorization endpoint", async () => {
    routes["PATCH /devices/7/authorization"] = { ok: true };
    routes["PATCH /devices/8/authorization"] = { ok: true };
    render(<QuarantineControls />);
    await screen.findByText("new-phone");
    await userEvent.click(within(row("new-phone")).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(calls("PATCH /devices/7/authorization")).toHaveLength(1));
    expect(JSON.parse(calls("PATCH /devices/7/authorization")[0][1].body)).toEqual({ state: 1 });
    expect(await screen.findByText("new-phone is approved and can use the internet.")).toBeInTheDocument();
    await userEvent.click(within(row("guest-laptop")).getByRole("button", { name: "Block" }));
    await waitFor(() => expect(calls("PATCH /devices/8/authorization")).toHaveLength(1));
    expect(JSON.parse(calls("PATCH /devices/8/authorization")[0][1].body)).toEqual({ state: 2 });
    expect(calls("GET /quarantine/devices").length).toBeGreaterThanOrEqual(3);
  });

  it("does not claim a device is blocked while protection is off", async () => {
    routes["PATCH /devices/7/authorization"] = { id: 7, is_authorized: 2, protection_on: false };
    render(<QuarantineControls />);
    await screen.findByText("new-phone");
    await userEvent.click(within(row("new-phone")).getByRole("button", { name: "Block" }));
    expect(await screen.findByText("Marked as blocked. This takes effect once protection is on.")).toBeInTheDocument();
    expect(screen.queryByText("new-phone is blocked.")).toBeNull();
  });

  it("starts 1 hour / 4 hour / 1 day guest passes and ends one", async () => {
    routes["POST /devices/7/guest-pass"] = { device_id: 7, hours: 1, guest_pass_until: "2026-01-01T00:00:00+00:00" };
    routes["DELETE /devices/8/guest-pass"] = { device_id: 8, ended: true };
    render(<QuarantineControls />);
    await screen.findByText("new-phone");
    for (const duration of ["1 hour", "4 hours", "1 day"]) {
      await userEvent.click(within(row("new-phone")).getByRole("button", { name: `Guest pass for ${duration}` }));
      await waitFor(() => expect(within(row("new-phone")).getByRole("button", { name: "Approve" })).toBeEnabled());
    }
    expect(calls("POST /devices/7/guest-pass").map(([, o]) => JSON.parse(o.body))).toEqual([{ hours: 1 }, { hours: 4 }, { hours: 24 }]);
    expect(within(row("new-phone")).queryByRole("button", { name: "End guest pass" })).toBeNull();
    await userEvent.click(within(row("guest-laptop")).getByRole("button", { name: "End guest pass" }));
    await waitFor(() => expect(calls("DELETE /devices/8/guest-pass")).toHaveLength(1));
  });

  it("offers guest passes only while new devices are being held", async () => {
    // In the review-only mode a waiting device is already online, so a pass would change nothing.
    routes["GET /settings/quarantine"] = settings("guest_limited");
    render(<QuarantineControls />);
    await screen.findByText("new-phone");
    expect(within(row("new-phone")).queryByRole("button", { name: /Guest pass for/ })).toBeNull();
    expect(within(row("new-phone")).getByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(within(row("guest-laptop")).getByRole("button", { name: "End guest pass" })).toBeInTheDocument();
  });

  it("shows a friendly notice when an action fails", async () => {
    render(<QuarantineControls />);
    await screen.findByText("new-phone");
    await userEvent.click(within(row("new-phone")).getByRole("button", { name: "Approve" }));
    expect(await screen.findByText("Couldn't save that decision. Try again in a moment.")).toBeInTheDocument();
  });

  it("says so when the settings can't be loaded, and keeps the choices locked", async () => {
    delete routes["GET /settings/quarantine"];
    render(<QuarantineControls />);
    expect(await screen.findByText("Couldn't load the new-device settings just now. Try again in a moment.")).toBeInTheDocument();
    for (const radio of screen.getAllByRole("radio")) expect(radio).toBeDisabled();
  });

  it("explains an empty list", async () => {
    routes["GET /settings/quarantine"] = settings("off");
    routes["GET /quarantine/devices"] = [];
    render(<QuarantineControls />);
    expect(await screen.findByText("Nothing is waiting. New devices get online right away.")).toBeInTheDocument();
  });

  it("formats remaining time", () => {
    expect(formatRemaining(7200)).toBe("2 h left");
    expect(formatRemaining(600)).toBe("10 min left");
    expect(formatRemaining(20)).toBe("Less than a minute left");
    expect(formatRemaining(null)).toBe("Less than a minute left");
  });

  it("renders in Spanish", async () => {
    setLanguage("es");
    render(<QuarantineControls />);
    expect(await screen.findByText("new-phone")).toBeInTheDocument();
    expect(screen.getByText(es["New device approval"])).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: new RegExp(es["Hold new devices until I approve them"]) })).toBeChecked();
    expect(screen.getByText("Conectado con pase de invitado: quedan 1 h 30 min")).toBeInTheDocument();
    expect(within(screen.getByRole("group", { name: "Acciones para new-phone" })).getByRole("button", { name: "Pase de invitado de 4 horas" })).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/Waiting|Approve|Guest pass/);
  });
});
