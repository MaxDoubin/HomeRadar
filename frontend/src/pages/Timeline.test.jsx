import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api", () => ({ api: vi.fn() }));
import { api } from "../api";
import { Timeline, groupByDay } from "./Timeline";
import { WeeklySummaryCard } from "../components/WeeklySummaryCard";
import { ImpactCard } from "../components/ImpactCard";
import { setLanguage } from "../lib/i18n";

const now = new Date();
const iso = (daysAgo, hour = 10) => new Date(now.getFullYear(), now.getMonth(), now.getDate() - daysAgo, hour, 5).toISOString();
const item = (id, kind, title, daysAgo, over = {}) => ({ id, ts: iso(daysAgo), kind, severity: "info", title, detail: "", device_id: null, device_name: null, meta: {}, ...over });

beforeEach(() => { api.mockReset(); setLanguage("en"); });
afterEach(() => setLanguage("en"));

describe("groupByDay", () => {
  it("labels Today and Yesterday and keeps newest first", () => {
    const groups = groupByDay([item("a", "new_device", "A", 0), item("b", "approval", "B", 0), item("c", "block", "C", 1), item("d", "block", "D", 5)]);
    expect(groups.map((g) => g.items.length)).toEqual([2, 1, 1]);
    expect(groups[0].label).toBe("Today");
    expect(groups[1].label).toBe("Yesterday");
  });
});

describe("Timeline page", () => {
  it("shows grouped items, opens the related device, and filters by type", async () => {
    const user = userEvent.setup();
    const onOpenDevice = vi.fn();
    api.mockResolvedValue({ items: [item("e:1", "new_device", "Maya's phone joined your network", 0, { device_id: 7, device_name: "Maya's phone" }), item("e:2", "alert_resolved", "An alert was marked as handled", 1)], has_more: false, next_cursor: null });
    render(<Timeline onOpenDevice={onOpenDevice} />);
    expect(await screen.findByText("Maya's phone joined your network")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Today" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Yesterday" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /load more/i })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Open Maya's phone" }));
    expect(onOpenDevice).toHaveBeenCalledWith(7);
    await user.click(screen.getByRole("button", { name: "Alerts" }));
    await waitFor(() => expect(api).toHaveBeenLastCalledWith(expect.stringContaining("kind=alerts")));
  });

  it("loads more with the cursor and does not duplicate items", async () => {
    const user = userEvent.setup();
    api.mockResolvedValueOnce({ items: [item("e:1", "block", "First", 0)], has_more: true, next_cursor: "cur1" })
      .mockResolvedValueOnce({ items: [item("e:1", "block", "First", 0), item("e:2", "block", "Second", 2)], has_more: false, next_cursor: null });
    render(<Timeline />);
    await screen.findByText("First");
    await user.click(screen.getByRole("button", { name: "Load more" }));
    await screen.findByText("Second");
    expect(api).toHaveBeenLastCalledWith(expect.stringContaining("before=cur1"));
    expect(screen.getAllByText("First")).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Load more" })).not.toBeInTheDocument();
  });

  it("shows empty and error states, and retries", async () => {
    const user = userEvent.setup();
    api.mockRejectedValueOnce(new Error("x")).mockResolvedValueOnce({ items: [], has_more: false });
    render(<Timeline />);
    expect(await screen.findByRole("alert")).toHaveTextContent("couldn't load your activity");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Nothing to report yet")).toBeInTheDocument();
  });

  it("speaks Spanish", async () => {
    setLanguage("es");
    api.mockResolvedValue({ items: [item("e:1", "block", "Algo", 0), item("e:2", "block", "Otro", 1)], has_more: false });
    render(<Timeline />);
    expect(await screen.findByRole("heading", { name: "Hoy" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Ayer" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Alertas" })).toBeInTheDocument();
  });
});

describe("WeeklySummaryCard", () => {
  it("shows non-zero counts, highlights and navigates to the timeline", async () => {
    const user = userEvent.setup();
    const onNavigate = vi.fn();
    api.mockResolvedValue({ headline: "Busy week", counts: { threats_stopped: 1, trackers_blocked: 42, new_devices: 0, alerts_raised: 2 }, highlights: ["Maya's phone was your busiest device"] });
    render(<WeeklySummaryCard onNavigate={onNavigate} />);
    expect(await screen.findByText("Busy week")).toBeInTheDocument();
    const region = screen.getByRole("region", { name: "This week" });
    expect(within(region).getByText("1 threat stopped")).toBeInTheDocument();
    expect(within(region).getByText("42 trackers blocked")).toBeInTheDocument();
    expect(within(region).queryByText(/new device/)).not.toBeInTheDocument();
    expect(within(region).getByText("Maya's phone was your busiest device")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "See what happened" }));
    expect(onNavigate).toHaveBeenCalledWith("Timeline");
  });

  it("handles a quiet week and failures", async () => {
    api.mockResolvedValueOnce({ counts: {} });
    const { unmount } = render(<WeeklySummaryCard />);
    expect(await screen.findByText(/quiet week/i)).toBeInTheDocument();
    unmount();
    api.mockRejectedValueOnce(new Error("x"));
    render(<WeeklySummaryCard />);
    expect(await screen.findByText(/couldn't load this week/i)).toBeInTheDocument();
  });
});

describe("ImpactCard", () => {
  it("shows each number with its label, in Spanish too", async () => {
    api.mockResolvedValue({ threats_stopped: { value: 1 }, trackers_blocked: { value: 1234 }, devices_protected: { value: 9 }, days_protected: { value: 30 } });
    const { unmount } = render(<ImpactCard />);
    expect(await screen.findByText("1,234")).toBeInTheDocument();
    expect(screen.getByText("threat stopped")).toBeInTheDocument();
    expect(screen.getByText("trackers blocked")).toBeInTheDocument();
    // Lifetime device and day counts don't depend on protection being on, so they aren't called "protected".
    expect(screen.getByText("devices watched over")).toBeInTheDocument();
    expect(screen.getByText("days with Home Radar")).toBeInTheDocument();
    expect(screen.queryByText(/protected|of protection/)).not.toBeInTheDocument();
    unmount();
    setLanguage("es");
    render(<ImpactCard />);
    expect(await screen.findByText("dispositivos vigilados")).toBeInTheDocument();
    expect(screen.getByText("días con Home Radar")).toBeInTheDocument();
    expect(screen.getByText("rastreadores bloqueados")).toBeInTheDocument();
  });

  it("adds what it checked and what the family's own rules stopped", async () => {
    api.mockResolvedValue({ threats_stopped: { value: 1 }, lookups_checked: { value: 20500 }, other_blocked: { value: 1 } });
    const { container, unmount } = render(<ImpactCard />);
    const line = async (root) => { await waitFor(() => expect(root.querySelector(".impact-lookups")).not.toBeNull()); return root.querySelector(".impact-lookups"); };
    expect(await line(container)).toHaveTextContent("Home Radar checked 20,500 website lookups in that time. Your own rules, such as bedtime, blocked 1 more.", { normalizeWhitespace: true });
    unmount();
    setLanguage("es");
    api.mockResolvedValue({ lookups_checked: { value: 1 }, other_blocked: { value: 0 } });
    const { container: spanish, unmount: done } = render(<ImpactCard />);
    expect((await line(spanish)).textContent).toBe("Home Radar revisó 1\u00a0consulta de sitio web en ese tiempo.");
    done();
    api.mockResolvedValue({ threats_stopped: { value: 1 } }); // an older Home Radar
    const { container: old } = render(<ImpactCard />);
    await waitFor(() => expect(old.querySelector(".impact-grid")).not.toBeNull());
    expect(old.querySelector(".impact-lookups")).toBeNull();
  });

  it("renders nothing if the numbers cannot load", async () => {
    api.mockRejectedValue(new Error("x"));
    const { container } = render(<ImpactCard />);
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});

describe("ImpactCard semantics", () => {
  it("puts each label before its number in the description list", async () => {
    api.mockResolvedValue({ threats_stopped: { value: 1 }, trackers_blocked: { value: 1200 }, devices_protected: { value: 5 }, days_protected: { value: 9 } });
    const { container } = render(<ImpactCard />);
    await screen.findByText("1,200");
    const first = container.querySelector(".impact-item");
    expect([...first.children].map((el) => el.tagName)).toEqual(["DT", "DD", "DD"]);
    expect(screen.getByText("threat stopped")).toBeInTheDocument();
  });
});
