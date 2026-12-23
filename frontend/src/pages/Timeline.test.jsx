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

// What the appliance sends with a device nobody named, and with one the family did.
const plug = { custom_name: null, friendly_name: null, hostname: null, model: null, vendor: "Espressif Inc.", vendor_name: "Espressif", brand: null, device_type: "iot_device", display_name: "Espressif smart device", uses_private_address: false };
const named = { ...plug, custom_name: "Kitchen smart device", display_name: "Kitchen smart device" };
const joined = (id, device, over = {}) => item(id, "new_device", `${device.display_name} joined your network`, 0, { device_id: 5, device_name: device.display_name, device, ...over });

describe("a device has one name in What happened too", () => {
  it("puts our own description in Spanish and leaves a family's name alone", async () => {
    setLanguage("es");
    api.mockResolvedValue({ items: [joined("e:1", plug), joined("e:2", named),
      item("a:3", "alert_raised", "New alert: Unusual activity from Espressif smart device", 0, { device_id: 5, device_name: plug.display_name, device: plug, detail: "Espressif smart device contacted 203.0.113.9; AbuseIPDB confidence 95%." }),
      item("s:5", "score_change", "Espressif smart device's safety score dropped to 91", 0, { device_id: 5, device_name: plug.display_name, device: plug, detail: "It dropped from 100 to 91. Reason: Blocked from known malware sites 3 times: -9." }),
      item("e:4", "new_device", "Espressif smart device joined your network", 1)], has_more: false }); // the last from an older Home Radar
    render(<Timeline onOpenDevice={vi.fn()} />);
    expect(await screen.findByText("Dispositivo inteligente Espressif se conectó a tu red")).toBeInTheDocument();
    // Without the device beside it nobody can tell whose words they are, so they stay as sent.
    expect(screen.getByText("Espressif smart device se conectó a tu red")).toBeInTheDocument();
    expect(screen.getByText("Kitchen smart device se conectó a tu red")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Abrir Dispositivo inteligente Espressif" })).toHaveLength(3);
    expect(screen.getByText("Bajó de 100 a 91. Motivo: Se le bloqueó la entrada a sitios de malware conocidos 3 veces: -9.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Abrir Kitchen smart device" })).toBeInTheDocument();
    expect(screen.getByText("Alerta nueva: Actividad inusual del dispositivo inteligente Espressif")).toBeInTheDocument();
    expect(screen.getByText("Dispositivo inteligente Espressif se comunicó con 203.0.113.9; certeza de AbuseIPDB: 95%.")).toBeInTheDocument();
  });

  it("says so when an entry was made up for a demonstration", async () => {
    api.mockResolvedValue({ items: [joined("e:1", plug, { meta: { simulated: true } }), joined("e:2", named),
      item("e:3", "pause", "Simulated: Leo's school-night bedtime started", 0, { detail: "Simulated: Leo's school-night bedtime started", meta: { simulated: true } })], has_more: false });
    const { unmount } = render(<Timeline />);
    const row = (text) => screen.getByText(text).closest("li");
    await screen.findByText("Espressif smart device joined your network");
    expect(within(row("Espressif smart device joined your network")).getByText("Simulated")).toBeInTheDocument();
    expect(within(row("Kitchen smart device joined your network")).queryByText("Simulated")).toBeNull();
    expect(within(row("Leo's school-night bedtime started")).getAllByText(/Simulated/)).toHaveLength(1);
    unmount();
    setLanguage("es");
    render(<Timeline />);
    expect(await screen.findByText("Empezó la hora de dormir entre semana de Leo")).toBeInTheDocument();
    expect(screen.getAllByText("Simulada")).toHaveLength(2);
  });
});

describe("WeeklySummaryCard", () => {
  it("speaks Spanish, with each device's usual name", async () => {
    setLanguage("es");
    api.mockResolvedValue({ headline: "2 lookups of dangerous websites stopped this week, and 2 new devices joined.", counts: { threats_stopped: 2 }, devices: [plug, named],
      highlights: ["Home Radar stopped 2 lookups of dangerous websites. Most came from Espressif smart device.", "2 new devices joined your network: Kitchen smart device, Espressif smart device."] });
    render(<WeeklySummaryCard />);
    expect(await screen.findByText("Esta semana se detuvieron 2 consultas de sitios web peligrosos y se conectaron 2 dispositivos nuevos.")).toBeInTheDocument();
    expect(screen.getByText("Home Radar detuvo 2 consultas de sitios web peligrosos. La mayoría vino del dispositivo inteligente Espressif.")).toBeInTheDocument();
    expect(screen.getByText("Se conectaron 2 dispositivos nuevos a tu red: Kitchen smart device, Dispositivo inteligente Espressif.")).toBeInTheDocument();
  });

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

  it("puts the sentences the appliance writes into Spanish", async () => {
    setLanguage("es");
    api.mockResolvedValueOnce({ headline: "6 lookups of dangerous websites stopped this week, and 7 new devices joined.", counts: { threats_stopped: 6 }, highlights: [] });
    const { unmount } = render(<WeeklySummaryCard />);
    expect(await screen.findByText(/^Esta semana se detuvieron 6 consultas de sitios web peligrosos/)).toBeInTheDocument();
    unmount();
    api.mockResolvedValueOnce({ headline: "", counts: { threats_stopped: 6 }, highlights: ["Home Radar stopped 6 lookups of dangerous websites. Most came from Espressif device.", "7 new devices joined your network: Kids' tablet and 6 more."] });
    render(<WeeklySummaryCard />);
    expect(await screen.findByText(/^Home Radar detuvo 6 consultas de sitios web peligrosos\. .*Espressif device/)).toBeInTheDocument();
    expect(screen.queryByText(/dangerous|joined|Most came/)).toBeNull();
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

  it("adds what it checked and what it blocked for other reasons", async () => {
    api.mockResolvedValue({ threats_stopped: { value: 1 }, lookups_checked: { value: 20500 }, other_blocked: { value: 1 } });
    const { container, unmount } = render(<ImpactCard />);
    const line = async (root) => { await waitFor(() => expect(root.querySelector(".impact-lookups")).not.toBeNull()); return root.querySelector(".impact-lookups"); };
    expect(await line(container)).toHaveTextContent("Home Radar checked 20,500 website lookups in that time. It also blocked 1 for other reasons, such as bedtime or a way around its protection.", { normalizeWhitespace: true });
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
