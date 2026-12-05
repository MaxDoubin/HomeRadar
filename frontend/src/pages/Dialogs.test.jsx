import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api }));

import { DeviceDrawer } from "./DeviceDrawer";
import { ReportCard, groupAlerts } from "./ReportCard";
import { SetupWizard } from "./SetupWizard";

const deviceA = { id: 1, hostname: "kitchen-echo", device_type: "speaker", vendor: "Amazon", ip: "192.168.1.20", mac: "aa:bb:cc:00:00:01", trust_score: 80, is_authorized: 1, fingerprint_confidence: 0.9, first_seen: "2026-01-01T00:00:00Z" };
const deviceB = { ...deviceA, id: 2, hostname: "kids-tablet", device_type: "tablet", ip: "192.168.1.21", mac: "aa:bb:cc:00:00:02", trust_score: 55, is_authorized: 0 };

function deferred() { let resolve; const promise = new Promise((r) => { resolve = r; }); return { promise, resolve }; }

function routes(overrides = {}) {
  return (path) => {
    for (const [pattern, value] of Object.entries(overrides)) if (path.includes(pattern)) return typeof value === "function" ? value(path) : Promise.resolve(value);
    if (path.endsWith("/trust")) return Promise.resolve({ reasons: [`reason for ${path.split("/")[2]}`] });
    if (path.includes("/traffic")) return Promise.resolve([]);
    if (path.endsWith("/policy")) return Promise.resolve({ internet_enabled: true, blocked_domains: [], block_start: null, block_end: null });
    if (path.endsWith("/findings")) return Promise.resolve([]);
    if (path.endsWith("/habits")) return Promise.resolve({ status: "learning", samples: 3, samples_needed: 48 });
    if (path === "/bedtime") return Promise.resolve({ devices: [] });
    if (path === "/settings") return Promise.resolve({ household_name: "Test Home" });
    return Promise.resolve({});
  };
}

beforeEach(() => { mocks.api.mockReset(); mocks.api.mockImplementation(routes()); });
afterEach(() => vi.restoreAllMocks());

describe("Device drawer dialog", () => {
  it("focuses the device name, closes on Escape and returns focus to the opener", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    function Page() {
      const [open, setOpen] = React.useState(false);
      return <><button onClick={() => setOpen(true)}>Row</button><DeviceDrawer device={open ? deviceA : null} onClose={() => { onClose(); setOpen(false); }} onUpdate={() => {}} /></>;
    }
    render(<Page />);
    const row = screen.getByRole("button", { name: "Row" });
    await user.click(row);
    const dialog = screen.getByRole("dialog", { name: "kitchen-echo" });
    expect(within(dialog).getByRole("heading", { name: "kitchen-echo", level: 2 })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(row).toHaveFocus();
  });

  it("keeps Tab inside the drawer", async () => {
    const user = userEvent.setup();
    render(<><button>Outside</button><DeviceDrawer device={deviceA} onClose={() => {}} onUpdate={() => {}} /></>);
    const dialog = screen.getByRole("dialog");
    for (let i = 0; i < 25; i += 1) {
      await user.tab();
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
    await user.tab({ shift: true });
    expect(dialog.contains(document.activeElement)).toBe(true);
  });

  it("groups the detail into headed sections and tucks IP and MAC under Technical details", async () => {
    render(<DeviceDrawer device={deviceA} onClose={() => {}} onUpdate={() => {}} />);
    const dialog = screen.getByRole("dialog");
    for (const name of ["Overview", "Activity & habits", "Rules & bedtime", "Security checks", "Privacy"]) {
      expect(within(dialog).getByRole("heading", { name })).toBeInTheDocument();
    }
    const details = within(dialog).getByText("Technical details").closest("details");
    expect(details).not.toHaveAttribute("open");
    expect(within(details).getByText("192.168.1.20")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Trust this device" })).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Block this device" })).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Reset decision" })).toBeInTheDocument();
    expect(await within(dialog).findByText("reason for 1")).toBeInTheDocument();
  });

  it("shows loading states per section and error states instead of silence", async () => {
    const trust = deferred();
    mocks.api.mockImplementation(routes({ "/trust": () => trust.promise, "/findings": () => Promise.reject(new Error("nope")) }));
    render(<DeviceDrawer device={deviceA} onClose={() => {}} onUpdate={() => {}} />);
    expect(screen.getByText("Calculating…")).toBeInTheDocument();
    expect(await screen.findByText(/couldn't load the exposure check/i)).toBeInTheDocument();
    trust.resolve({ reasons: ["late reason"] });
    expect(await screen.findByText("late reason")).toBeInTheDocument();
  });

  it("never shows the previous device's data and ignores a slow stale response", async () => {
    const slowTrustA = deferred();
    mocks.api.mockImplementation(routes({ "/devices/1/trust": () => slowTrustA.promise }));
    const { rerender } = render(<DeviceDrawer device={deviceA} onClose={() => {}} onUpdate={() => {}} />);
    rerender(<DeviceDrawer device={deviceB} onClose={() => {}} onUpdate={() => {}} />);
    expect(await screen.findByText("reason for 2")).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "kids-tablet" })).toBeInTheDocument();
    slowTrustA.resolve({ reasons: ["reason for 1"] });
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText("reason for 1")).not.toBeInTheDocument();
    expect(screen.getByText("reason for 2")).toBeInTheDocument();
  });

  it("saves the policy to the device that is open", async () => {
    const user = userEvent.setup();
    render(<DeviceDrawer device={deviceB} onClose={() => {}} onUpdate={() => {}} />);
    await user.click(await screen.findByRole("button", { name: "Save" }));
    await waitFor(() => expect(mocks.api.mock.calls.some(([path, opts]) => path === "/devices/2/policy" && opts?.method === "PUT")).toBe(true));
  });

  it("explains a failed decision", async () => {
    const user = userEvent.setup();
    mocks.api.mockImplementation(routes({ "/authorization": () => Promise.reject(new Error("Server said no")) }));
    render(<DeviceDrawer device={deviceA} onClose={() => {}} onUpdate={() => {}} />);
    await user.click(screen.getByRole("button", { name: "Block this device" }));
    expect(await screen.findByText("Server said no")).toBeInTheDocument();
  });
});

describe("Report card dialog", () => {
  const alert = (id, title, extra = {}) => ({ id, title, severity: "warning", description: "", device_id: null, ...extra });

  it("groups identical alerts with a count and lists every group within a cap", async () => {
    const alerts = [
      ...[1, 2, 3, 4].map((id) => alert(id, "New device connected", { description: "simulated", device_id: id % 2 ? 1 : 2 })),
      ...Array.from({ length: 10 }, (_, i) => alert(100 + i, `Odd note ${i}`)),
    ];
    render(<ReportCard data={{ status: { security_score: 70 }, devices: [deviceA, deviceB], alerts, traffic: { blocked: 3 } }} onClose={() => {}} />);
    const dialog = screen.getByRole("dialog", { name: /test home|your household/i });
    expect(within(dialog).getAllByText(/new device connected/i)).toHaveLength(1);
    expect(within(dialog).getByText("4 alerts")).toBeInTheDocument();
    expect(within(dialog).getByText("Devices: kitchen-echo, kids-tablet")).toBeInTheDocument();
    expect(within(dialog).getByText(/14 open alerts, grouped into 11 kinds/i)).toBeInTheDocument();
    expect(within(dialog).getByText(/and 3.more alerts in 3.other kinds/i)).toBeInTheDocument();
    expect(within(dialog).getByText("What went well")).toBeInTheDocument();
    expect(within(dialog).getByText("Your next 3 steps")).toBeInTheDocument();
  });

  it("merges alerts of one kind whose titles differ only by detail", () => {
    const groups = groupAlerts([alert(1, "Suspicious connection: 203.0.113.1"), alert(2, "Suspicious connection: 203.0.113.2")], []);
    expect(groups).toHaveLength(1);
    expect(groups[0].title).toBe("Suspicious connection");
    expect(groups[0].specifics).toEqual(["203.0.113.1", "203.0.113.2"]);
  });

  it("groupAlerts puts serious alerts first", () => {
    const groups = groupAlerts([alert(1, "Low", { severity: "low" }), alert(2, "Bad", { severity: "critical" })], []);
    expect(groups.map((g) => g.title)).toEqual(["Bad", "Low"]);
  });

  it("focuses the title, closes on Escape and restores focus", async () => {
    const user = userEvent.setup();
    function Page() {
      const [open, setOpen] = React.useState(false);
      return <><button onClick={() => setOpen(true)}>Report</button>{open && <ReportCard data={{ devices: [], alerts: [] }} onClose={() => setOpen(false)} />}</>;
    }
    render(<Page />);
    const opener = screen.getByRole("button", { name: "Report" });
    await user.click(opener);
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });
});

describe("Setup wizard dialog", () => {
  it("is a modal dialog, traps focus, and ignores Escape so setup progress isn't lost", async () => {
    const user = userEvent.setup();
    render(<><button>Page</button><SetupWizard onComplete={() => {}} /></>);
    const dialog = screen.getByRole("dialog", { name: /turn this machine/i });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(within(dialog).getByRole("heading", { level: 1 })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    for (let i = 0; i < 6; i += 1) {
      await user.tab();
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
    await user.tab({ shift: true });
    expect(dialog.contains(document.activeElement)).toBe(true);
  });

  it("moves focus to each new step's heading", async () => {
    const user = userEvent.setup();
    render(<SetupWizard onComplete={() => {}} />);
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(screen.getByRole("heading", { name: /choose safe network defaults/i })).toHaveFocus();
  });
});
