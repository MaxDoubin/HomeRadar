import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api", () => ({ api: vi.fn() }));
import { api } from "../api";
import { setLanguage } from "../lib/i18n";
import { Devices, DEVICE_VIEW_KEY, applyDeviceView, filterCounts, isOnline, loadDeviceView } from "./Devices";

const now = Date.now();
const ago = (minutes) => new Date(now - minutes * 60000).toISOString();
const devices = [
  { id: 1, hostname: "living-room-tv", vendor: "Samsung", ip: "192.168.1.10", mac: "AA:BB:CC:00:11:22", device_type: "smart_tv", is_authorized: 1, trust_score: 90, last_seen: ago(1), person_id: 7 },
  { id: 2, hostname: "unknown-cam", vendor: "Shenzhen Foo", ip: "192.168.1.20", mac: "DE:AD:BE:EF:00:02", device_type: "iot_camera", is_authorized: 0, trust_score: 40, last_seen: ago(5) },
  { id: 3, hostname: "old-laptop", vendor: "Dell", ip: "192.168.1.30", mac: "10:20:30:40:50:60", device_type: "laptop", is_authorized: 2, trust_score: 10, last_seen: ago(120) },
  { id: 4, hostname: "amy-phone", vendor: "Apple", ip: "192.168.1.40", mac: "10:20:30:40:50:61", device_type: "phone", is_authorized: 1, trust_score: 70, last_seen: ago(16) },
];
const ids = (list) => list.map((d) => d.id);
const rowNames = () => [...document.querySelectorAll(".device-row strong")].map((el) => el.textContent);

beforeEach(() => {
  window.sessionStorage.clear();
  api.mockReset();
  api.mockImplementation((path) => Promise.resolve(path === "/people" ? [{ id: 7, name: "Amy", emoji: "🦊" }] : { buckets: [] }));
});
afterEach(() => setLanguage("en"));

describe("device view helpers", () => {
  it("treats a device seen within 15 minutes as online", () => {
    expect(isOnline({ last_seen: ago(14) }, now)).toBe(true);
    expect(isOnline({ last_seen: ago(16) }, now)).toBe(false);
    expect(isOnline({ last_seen: null }, now)).toBe(false);
  });
  it("counts each filter", () => {
    expect(filterCounts(devices, now)).toEqual({ all: 4, pending: 1, trusted: 2, blocked: 1, online: 2 });
  });
  it("combines search, filter and sort", () => {
    expect(ids(applyDeviceView(devices, { filter: "trusted", sort: "name" }, now))).toEqual([4, 1]);
    expect(ids(applyDeviceView(devices, { filter: "trusted", query: "samsung" }, now))).toEqual([1]);
    expect(ids(applyDeviceView(devices, { filter: "online", sort: "trust" }, now))).toEqual([2, 1]);
    expect(ids(applyDeviceView(devices, { sort: "last_seen" }, now))).toEqual([1, 2, 4, 3]);
    expect(ids(applyDeviceView(devices, { sort: "trust" }, now))).toEqual([3, 2, 4, 1]);
    expect(ids(applyDeviceView(devices, { filter: "nope", sort: "nope" }, now))).toEqual(ids(applyDeviceView(devices, {}, now)));
  });
  it("does not reorder the caller's array", () => {
    const copy = [...devices];
    applyDeviceView(devices, { sort: "trust" }, now);
    expect(devices).toEqual(copy);
  });
  it("ignores unknown or corrupt saved choices", () => {
    window.sessionStorage.setItem(DEVICE_VIEW_KEY, "{not json");
    expect(loadDeviceView()).toEqual({ filter: "all", sort: "name" });
    window.sessionStorage.setItem(DEVICE_VIEW_KEY, JSON.stringify({ filter: "bogus", sort: "trust" }));
    expect(loadDeviceView()).toEqual({ filter: "all", sort: "trust" });
  });
});

describe("Devices filters and sort", () => {
  it("shows chips with counts and filters on click", async () => {
    render(<Devices devices={devices} onSelect={() => {}} onScan={() => {}} />);
    const group = screen.getByRole("group", { name: "Filter devices" });
    expect(within(group).getByRole("button", { name: "All 4" })).toHaveAttribute("aria-pressed", "true");
    expect(within(group).getByRole("button", { name: "Online now 2" })).toBeInTheDocument();
    await userEvent.click(within(group).getByRole("button", { name: "Blocked 1" }));
    expect(rowNames()).toHaveLength(1);
    expect(screen.getByText("1 result")).toBeInTheDocument();
    expect(JSON.parse(window.sessionStorage.getItem(DEVICE_VIEW_KEY))).toEqual({ filter: "blocked", sort: "name" });
  });
  it("combines chips with search and updates counts to the search", async () => {
    render(<Devices devices={devices} onSelect={() => {}} onScan={() => {}} />);
    await userEvent.type(screen.getByLabelText("Search devices"), "192.168");
    await userEvent.click(screen.getByRole("button", { name: "Trusted 2" }));
    expect(rowNames()).toHaveLength(2);
    await userEvent.type(screen.getByLabelText("Search devices"), " apple");
    expect(screen.getByRole("button", { name: "Trusted 1" })).toBeInTheDocument();
    expect(rowNames()).toHaveLength(1);
  });
  it("sorts and remembers the choice across remounts", async () => {
    const { unmount } = render(<Devices devices={devices} onSelect={() => {}} onScan={() => {}} />);
    await userEvent.selectOptions(screen.getByLabelText("Sort by"), "trust");
    const sorted = rowNames();
    expect(sorted).toHaveLength(4);
    unmount();
    render(<Devices devices={devices} onSelect={() => {}} onScan={() => {}} />);
    expect(screen.getByLabelText("Sort by")).toHaveValue("trust");
    expect(rowNames()).toEqual(sorted);
  });
  it("offers a way back when a filter has no devices", async () => {
    render(<Devices devices={devices.filter((d) => d.is_authorized !== 2)} onSelect={() => {}} onScan={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Blocked 0" }));
    expect(screen.getByRole("status")).toHaveTextContent("No devices in “Blocked” right now.");
    await userEvent.click(screen.getByRole("button", { name: "Show all devices" }));
    expect(rowNames()).toHaveLength(3);
  });
  it("shows the owner chip when people are available", async () => {
    render(<Devices devices={devices} onSelect={() => {}} onScan={() => {}} />);
    const chip = await screen.findByTitle("Belongs to Amy");
    expect(chip).toHaveTextContent("🦊 Amy");
    expect(document.querySelectorAll(".owner-chip")).toHaveLength(1);
    expect(api.mock.calls.filter(([path]) => path === "/people")).toHaveLength(1);
  });
  it("works without owners when /people fails, and skips the request when no device has an owner", async () => {
    api.mockImplementation((path) => (path === "/people" ? Promise.reject(new Error("404")) : Promise.resolve({ buckets: [] })));
    const { unmount } = render(<Devices devices={devices} onSelect={() => {}} onScan={() => {}} />);
    expect(rowNames()).toHaveLength(4);
    await Promise.resolve();
    expect(document.querySelector(".owner-chip")).toBeNull();
    unmount();
    api.mockClear();
    render(<Devices devices={devices.map((d) => ({ ...d, person_id: undefined }))} onSelect={() => {}} onScan={() => {}} />);
    expect(api.mock.calls.some(([path]) => path === "/people")).toBe(false);
  });
  it("is translated to Spanish", () => {
    setLanguage("es");
    render(<Devices devices={devices} onSelect={() => {}} onScan={() => {}} />);
    expect(screen.getByRole("group", { name: "Filtrar dispositivos" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "En línea ahora 2" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Todos 4" })).toBeInTheDocument();
    expect(screen.getByLabelText("Ordenar por")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Tipo" })).toBeInTheDocument();
  });
});
