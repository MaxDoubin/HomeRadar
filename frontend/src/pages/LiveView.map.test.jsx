import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api", () => ({ api: vi.fn(() => Promise.resolve(null)) }));

import LiveView, { eventHour, hiddenDevices, nodeDescription } from "./LiveView";

const types = ["smart_speaker", "iot_camera", "smart_tv", "phone", "laptop", "game_console"];
const devices = [
  { id: 100, hostname: "router", device_type: "router", is_authorized: 1, ip: "192.168.1.1" },
  ...Array.from({ length: 16 }, (_, index) => ({
    id: index + 1,
    hostname: index === 0 ? "The-Very-Long-Name-Of-The-Upstairs-Hallway-Smart-Speaker" : `device-${index + 1}`,
    device_type: types[index % types.length],
    is_authorized: index === 1 ? 0 : index === 2 ? 2 : 1,
    ip: `192.168.1.${index + 10}`,
    first_seen: "2024-01-01T00:00:00Z",
  })),
];

const renderLive = (props = {}) => {
  const onSelect = vi.fn();
  render(<LiveView data={{ devices, alerts: [] }} event={null} story={{ running: false, step: 0 }} demoAvailable={false}
    onRunScenario={() => {}} onPlayStory={() => {}} onAct={() => {}} onSelect={onSelect} {...props} />);
  return onSelect;
};

describe("What the map says about Home Radar itself", () => {
  const map = (status) => { renderLive({ data: { devices, alerts: [], status } }); return within(screen.getByRole("group", { name: /map of your home network/i })); };

  it("doesn't promise checks while protection is off", () => {
    expect(map({ dns_enabled: false }).getByText("Protection is off")).toBeInTheDocument();
    expect(screen.queryByText(/^Checks/)).toBeNull();
    expect(document.querySelector(".link-radar")).toHaveClass("off");
  });

  it("only claims website lookups while protection is on, and nothing before it knows", () => {
    expect(map({ dns_enabled: true }).getByText("Checks website lookups")).toBeInTheDocument();
    expect(document.querySelector(".link-radar")).not.toHaveClass("off");
    document.body.innerHTML = "";
    expect(map(undefined).queryByText(/Checks|Protection is off/)).toBeNull();
  });
});

describe("Live map accessibility", () => {
  it("gives every map node an accessible name with name, type and status", () => {
    renderLive();
    const map = screen.getByRole("group", { name: /map of your home network/i });
    const nodes = within(map).getAllByRole("button", { name: /, (trusted|blocked|needs review)/ });
    expect(nodes.length).toBe(13);
    expect(within(map).getByRole("button", { name: /^device 3, blocked, Smart TV/i })).toBeInTheDocument(); // starts with the label as drawn
    expect(within(map).getByRole("button", { name: /^device 2, needs review, camera/i })).toBeInTheDocument();
    const long = nodes[0];
    expect(long).toHaveAttribute("title", expect.stringContaining("The-Very-Long-Name-Of-The-Upstairs-Hallway-Smart-Speaker"));
  });

  it("makes the +N more chip open a selectable list of the hidden devices", async () => {
    const user = userEvent.setup();
    const onSelect = renderLive();
    expect(hiddenDevices(devices).map((device) => device.id)).toEqual([14, 15, 16]);
    const chip = screen.getByRole("button", { name: /\+3.more devices/ });
    expect(chip).toHaveAttribute("aria-expanded", "false");
    await user.click(chip);
    const list = screen.getByRole("group", { name: /not shown on the map/i });
    await user.click(within(list).getByRole("button", { name: /device-15/ }));
    expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ id: 15 }));
    expect(screen.queryByRole("group", { name: /not shown on the map/i })).toBeNull();
  });

  it("lists every device by name below the map for phones", () => {
    renderLive();
    const list = screen.getByRole("region", { name: /devices on your network/i });
    expect(within(list).getAllByRole("button").length).toBe(16);
  });

  it("shows no chip when everything fits", () => {
    renderLive({ data: { devices: devices.slice(0, 5), alerts: [] } });
    expect(screen.queryByRole("button", { name: /more device/ })).toBeNull();
  });

  it("describes a node", () => {
    expect(nodeDescription({ hostname: "Kids-Tablet", device_type: "tablet", is_authorized: 0, ip: "10.0.0.5" })).toBe("Kids-Tablet, needs review, Tablet, 10.0.0.5");
  });
});

describe("investigation text", () => {
  const event = (device) => ({ id: 1, kind: "new_device", device, alert: { id: 1, device_id: device.id, title: "New device", created_at: new Date().toISOString() } });

  it("does not claim a long-known device is new", () => {
    const device = { ...devices[1], is_authorized: 0 };
    renderLive({ event: event(device), data: { devices: [device], alerts: [] } });
    expect(screen.queryByText(/hasn't been on this network before/)).toBeNull();
  });

  it("says a just-seen device is new", async () => {
    const device = { ...devices[1], is_authorized: 0, first_seen: new Date().toISOString() };
    renderLive({ event: event(device), data: { devices: [device], alerts: [] } });
    expect(await screen.findByText(/hasn't been on this network before/, {}, { timeout: 3000 })).toBeInTheDocument();
  });
});

describe("eventHour", () => {
  it("prefers the appliance's hour", () => {
    expect(eventHour({ habits: { local_hour: 3 }, alert: { created_at: "2026-06-15T18:00:00Z" } })).toBe(3);
  });
  it("falls back to the event timestamp's hour, not the current time", () => {
    const stamp = new Date(2026, 5, 15, 3, 15).toISOString();
    expect(eventHour({ alert: { created_at: stamp } })).toBe(3);
  });
  it("returns null without a usable timestamp", () => {
    expect(eventHour({ alert: { created_at: "garbage" } })).toBeNull();
    expect(eventHour({})).toBeNull();
  });
});
