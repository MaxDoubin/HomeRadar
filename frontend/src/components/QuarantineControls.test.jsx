import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api", () => ({ api: vi.fn() }));
import { api } from "../api";
import { QuarantineControls, formatRemaining } from "./QuarantineControls";
import { setLanguage } from "../lib/i18n";
import es from "../i18n/es/quarantine";

const EXPLANATION = "Quarantine is off by default because a device that is suddenly offline can lock a family out of smart-home or work equipment. When on, only devices first seen AFTER it is enabled wait for your approval; devices already on your network, this appliance and your router are never quarantined. Turning it off releases everyone.";
const settings = (mode) => ({ mode, modes: ["off", "block", "guest_limited"], activated_at: null, explanation: EXPLANATION });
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
  it("shows the mode, the backend explanation and waiting devices", async () => {
    render(<QuarantineControls />);
    expect(await screen.findByText("new-phone")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Block new devices/ })).toBeChecked();
    expect(screen.getByText(EXPLANATION)).toBeInTheDocument();
    expect(screen.getByText("Guest pass: 1 h 30 min left")).toBeInTheDocument();
  });

  it("changes the mode with PUT", async () => {
    routes["PUT /settings/quarantine"] = settings("guest_limited");
    render(<QuarantineControls />);
    await screen.findByText("new-phone");
    await userEvent.click(screen.getByRole("radio", { name: /Guest-limited/ }));
    await waitFor(() => expect(calls("PUT /settings/quarantine")).toHaveLength(1));
    expect(JSON.parse(calls("PUT /settings/quarantine")[0][1].body)).toEqual({ mode: "guest_limited" });
    await waitFor(() => expect(screen.getByRole("radio", { name: /Guest-limited/ })).toBeChecked());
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

  it("starts 1h / 4h / 24h guest passes and ends one", async () => {
    routes["POST /devices/7/guest-pass"] = { device_id: 7 };
    routes["DELETE /devices/8/guest-pass"] = { device_id: 8, ended: true };
    render(<QuarantineControls />);
    await screen.findByText("new-phone");
    for (const hours of [1, 4, 24]) {
      await userEvent.click(within(row("new-phone")).getByRole("button", { name: `Guest pass for ${hours} h` }));
      await waitFor(() => expect(within(row("new-phone")).getByRole("button", { name: "Approve" })).toBeEnabled());
    }
    expect(calls("POST /devices/7/guest-pass").map(([, o]) => JSON.parse(o.body).hours)).toEqual([1, 4, 24]);
    expect(within(row("new-phone")).queryByRole("button", { name: "End guest pass" })).toBeNull();
    await userEvent.click(within(row("guest-laptop")).getByRole("button", { name: "End guest pass" }));
    await waitFor(() => expect(calls("DELETE /devices/8/guest-pass")).toHaveLength(1));
  });

  it("shows a friendly notice when an action fails", async () => {
    render(<QuarantineControls />);
    await screen.findByText("new-phone");
    await userEvent.click(within(row("new-phone")).getByRole("button", { name: "Approve" }));
    expect(await screen.findByText("Couldn't save that decision. Try again in a moment.")).toBeInTheDocument();
  });

  it("explains an empty queue", async () => {
    routes["GET /settings/quarantine"] = settings("off");
    routes["GET /quarantine/devices"] = [];
    render(<QuarantineControls />);
    expect(await screen.findByText(/No devices are waiting\. Turn a mode on/)).toBeInTheDocument();
  });

  it("formats remaining time", () => {
    expect(formatRemaining(7200)).toBe("2 h left");
    expect(formatRemaining(600)).toBe("10 min left");
    expect(formatRemaining(20)).toBe("Less than a minute left");
  });

  it("renders in Spanish, including the backend explanation", async () => {
    setLanguage("es");
    render(<QuarantineControls />);
    expect(await screen.findByText("new-phone")).toBeInTheDocument();
    expect(screen.getByText(es["New device approval"])).toBeInTheDocument();
    expect(screen.getByText(es[EXPLANATION])).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: new RegExp(es["Block new devices"]) })).toBeChecked();
    expect(screen.getByText("Pase de invitado: Quedan 1 h 30 min")).toBeInTheDocument();
  });
});
