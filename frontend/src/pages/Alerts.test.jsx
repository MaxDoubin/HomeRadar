import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Alerts, groupAlerts } from "./Alerts";

const make = (id, over = {}) => ({ id, title: "New device joined the network", description: "An unrecognized device connected.", severity: "warn", device_id: 7, created_at: new Date(2026, 0, 1, 10, id).toISOString(), ...over });
const warn1 = make(1); const warn2 = make(2); const warn3 = make(3);
const threat = make(4, { title: "Port scan detected", severity: "danger", device_id: 9 });
const info = make(5, { title: "Router restarted", severity: "info", device_id: null });
const sim = make(6, { title: "Odd traffic", severity: "info", device_id: 3, description: "Simulated by demo mode" });
const all = [warn1, warn2, warn3, threat, info, sim];

describe("groupAlerts", () => {
  it("groups identical title and device, newest first, and keeps different devices apart", () => {
    const groups = groupAlerts([warn1, warn2, make(8, { device_id: 8 }), threat]);
    expect(groups).toHaveLength(3);
    expect(groups[0].items.map((a) => a.id)).toEqual([2, 1]);
    expect(groups[0].lead.id).toBe(2);
  });
});

describe("Alerts page", () => {
  it("collapses repeats with a count and reveals them with Show all", async () => {
    const user = userEvent.setup();
    render(<Alerts alerts={[warn1, warn2, warn3]} onResolve={vi.fn()} onAlertAction={vi.fn()} />);
    expect(screen.getAllByRole("heading", { level: 3, name: warn1.title })).toHaveLength(1);
    expect(screen.getByText("3 times")).toBeInTheDocument();
    const toggle = screen.getByRole("button", { name: /show all 3/i });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await user.click(toggle);
    expect(screen.getAllByRole("button", { name: /^resolve the alert from/i })).toHaveLength(3);
    expect(screen.getByRole("button", { name: /hide the repeats/i })).toHaveAttribute("aria-expanded", "true");
  });

  it("filters with chips and shows counts", async () => {
    const user = userEvent.setup();
    render(<Alerts alerts={all} onResolve={vi.fn()} onAlertAction={vi.fn()} />);
    const chips = screen.getByRole("group", { name: /filter alerts/i });
    expect(within(chips).getByRole("button", { name: /^all 6/i })).toHaveAttribute("aria-pressed", "true");
    await user.click(within(chips).getByRole("button", { name: /^threats/i }));
    expect(screen.getByText("Port scan detected")).toBeInTheDocument();
    expect(screen.queryByText("Router restarted")).not.toBeInTheDocument();
    await user.click(within(chips).getByRole("button", { name: /^simulated/i }));
    expect(screen.getByText("Odd traffic")).toBeInTheDocument();
    expect(screen.queryByText("Port scan detected")).not.toBeInTheDocument();
    await user.click(within(chips).getByRole("button", { name: /^for your information/i }));
    expect(screen.getByText("Router restarted")).toBeInTheDocument();
    await user.click(within(chips).getByRole("button", { name: /^needs attention/i }));
    expect(screen.getByText("Port scan detected")).toBeInTheDocument();
    expect(screen.queryByText("Router restarted")).not.toBeInTheDocument();
  });

  it("asks for confirmation before resolving everything shown, one call per alert", async () => {
    const user = userEvent.setup();
    const onResolve = vi.fn(() => Promise.resolve());
    render(<Alerts alerts={all} onResolve={onResolve} onAlertAction={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: /^threats/i }));
    await user.click(screen.getByRole("button", { name: /resolve all shown \(1\)/i }));
    expect(onResolve).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: /^cancel$/i }));
    expect(onResolve).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: /^all/i }));
    await user.click(screen.getByRole("button", { name: /resolve all shown \(6\)/i }));
    await user.click(screen.getByRole("button", { name: /yes, resolve them all/i }));
    expect(onResolve.mock.calls.map((c) => c[0]).sort()).toEqual([1, 2, 3, 4, 5, 6]);
    expect(await screen.findByText(/6\s+alerts resolved/)).toBeInTheDocument();
  });

  it("reports partial failures and retries only the ones that failed", async () => {
    const user = userEvent.setup();
    let fail = true;
    const onResolve = vi.fn((id) => (id === 4 && fail ? Promise.reject(new Error("nope")) : Promise.resolve()));
    render(<Alerts alerts={[warn1, threat]} onResolve={onResolve} onAlertAction={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: /resolve all shown \(2\)/i }));
    await user.click(screen.getByRole("button", { name: /yes, resolve them all/i }));
    const alertBox = await screen.findByRole("alert");
    expect(alertBox).toHaveTextContent(/1\s+alert resolved/);
    expect(alertBox).toHaveTextContent(/1\s+alert couldn't be resolved/);
    fail = false;
    onResolve.mockClear();
    await user.click(screen.getByRole("button", { name: /try again/i }));
    expect(onResolve.mock.calls.map((c) => c[0])).toEqual([4]);
  });

  it("shows the calm all-clear state and an empty filter view", async () => {
    const user = userEvent.setup();
    const { rerender } = render(<Alerts alerts={[]} onResolve={vi.fn()} onAlertAction={vi.fn()} />);
    expect(screen.getByRole("heading", { name: /all clear/i })).toBeInTheDocument();
    rerender(<Alerts alerts={[warn1]} onResolve={vi.fn()} onAlertAction={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: /^threats/i }));
    expect(screen.getByText(/nothing in/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /show all alerts/i }));
    expect(screen.getByText(warn1.title)).toBeInTheDocument();
  });
});
