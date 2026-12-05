import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api", () => ({ api: vi.fn(() => Promise.resolve({ buckets: [] })) }));
import { Devices, filterDevices } from "./Devices";

const devices = [
  { id: 1, hostname: "living-room-tv", vendor: "Samsung", ip: "192.168.1.10", mac: "AA:BB:CC:00:11:22", device_type: "smart_tv", is_authorized: 1, trust_score: 90, last_seen: new Date().toISOString(), notes: "ssdp" },
  { id: 2, hostname: "unknown-cam", vendor: "Shenzhen Foo", ip: "192.168.1.20", mac: "DE:AD:BE:EF:00:02", device_type: "iot_camera", is_authorized: 0, trust_score: 40, last_seen: new Date().toISOString() },
  { id: 3, hostname: "old-laptop", vendor: "Dell", ip: "192.168.1.30", mac: "10:20:30:40:50:60", device_type: "laptop", is_authorized: 2, trust_score: 10, last_seen: new Date().toISOString() },
];
const ids = (list) => list.map((d) => d.id);

describe("filterDevices", () => {
  it("does not treat punctuation or IP-like words as a MAC fragment", () => {
    expect(ids(filterDevices(devices, "----"))).toEqual([]);
    expect(ids(filterDevices(devices, "1.1.1.1"))).toEqual([]);
  });
  it("matches name, IP, MAC, vendor, type and status labels case-insensitively", () => {
    expect(ids(filterDevices(devices, "LIVING"))).toEqual([1]);
    expect(ids(filterDevices(devices, "192.168.1.20"))).toEqual([2]);
    expect(ids(filterDevices(devices, "de:ad:be"))).toEqual([2]);
    expect(ids(filterDevices(devices, "deadbeef"))).toEqual([2]);
    expect(ids(filterDevices(devices, "dell"))).toEqual([3]);
    expect(ids(filterDevices(devices, "camera"))).toEqual([2]);
    expect(ids(filterDevices(devices, "trusted"))).toEqual([1]);
    expect(ids(filterDevices(devices, "blocked"))).toEqual([3]);
    expect(ids(filterDevices(devices, "needs review"))).toEqual([2]);
  });

  it("does not match JSON keys or unrelated fields", () => {
    expect(filterDevices(devices, "hostname")).toEqual([]);
    expect(filterDevices(devices, "trust_score")).toEqual([]);
    expect(filterDevices(devices, "ssdp")).toEqual([]);
    expect(filterDevices(devices, "is_authorized")).toEqual([]);
  });

  it("returns everything for an empty or blank query", () => {
    expect(filterDevices(devices, "  ")).toHaveLength(3);
  });
});

describe("Devices search", () => {
  it("shows a clear empty state with a way back", async () => {
    const user = userEvent.setup();
    render(<Devices devices={devices} onSelect={() => {}} onScan={() => {}} busy={false} />);
    await user.type(screen.getByRole("textbox", { name: /search devices/i }), "zzz");
    expect(screen.getByText(/No devices match/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /clear search/i }));
    expect(screen.queryByText(/No devices match/)).not.toBeInTheDocument();
    expect(screen.getByText("living-room-tv")).toBeInTheDocument();
  });
});
