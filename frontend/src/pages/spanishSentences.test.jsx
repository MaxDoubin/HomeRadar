// Every place that shows the backend's own words, one by one, on a Spanish page. Each
// test looks for the Spanish of one line, so it fails when that line stops asking the
// translator or forgets to say which device the sentence is about.
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api, getStoredToken: () => "tok", tokenReady: async () => "tok", downloadBackupFile: vi.fn() }));

import { setLanguage } from "../lib/i18n";
import { reportTips, vulnerabilitySummary } from "../insights";
import { BedtimeCard } from "../components/BedtimeCard";
import { DeviceBedtime } from "../components/DeviceBedtime";
import { SecurityChecksCard } from "../components/SecurityChecksCard";
import { WebsiteCheck } from "../components/WebsiteCheck";
import { WeeklySummaryCard } from "../components/WeeklySummaryCard";
import { Alerts } from "./Alerts";
import LiveView from "./LiveView";
import { Overview } from "./Overview";
import { Privacy } from "./Privacy";
import { DeviceCoverageList } from "./Protection";
import { ReportCard } from "./ReportCard";
import { Timeline } from "./Timeline";
import { ThisComputerSection } from "./settings/ThisComputerSection";
import backendSentences from "../i18n/backend-sentences.json";

// A device nobody named: the backend describes it, and that description is ours to translate.
const plug = { id: 7, device_id: 7, ip: "192.168.1.7", custom_name: null, friendly_name: null, hostname: null, model: null, vendor: "Espressif Inc.", brand: "Espressif", device_type: "iot_device", display_name: "Espressif smart device", name: "Espressif smart device", is_authorized: 1, trust_score: 50, trust_level: "low" };
const PLUG = "Dispositivo inteligente Espressif";
// A name the family chose, in words that look like a description.
const tablet = { ...plug, id: 8, device_id: 8, ip: "192.168.1.8", custom_name: "Kids smart device", display_name: "Kids smart device", name: "Kids smart device" };
// The backend's lines used below; the first test checks that it still writes them.
const MESSAGE = "The CISA catalog hasn't been downloaded yet. Update it from Settings to check your devices.";
const WARNING = "less than 500 MB disk space remains";
const PAUSED = "This device is paused, so allowing a website won't help until that changes.";
const HEADLINE = "2 lookups of dangerous websites stopped this week, and 1 new device joined.";
const week = { headline: HEADLINE, counts: {}, highlights: ["1 new device joined your network: Espressif smart device."], devices: [plug] };
const alert = (over = {}) => ({ id: 1, title: "New device connected", description: "Espressif smart device joined your network.", severity: "info", created_at: new Date().toISOString(), device_id: 7, device: plug, ...over });

function serve(map) {
  mocks.api.mockImplementation(async (path) => {
    const key = Object.keys(map).find((prefix) => path === prefix || path.startsWith(`${prefix}?`));
    if (!key) throw new Error("offline");
    return map[key];
  });
}

beforeEach(() => { serve({}); setLanguage("es"); });
afterEach(() => { setLanguage("en"); vi.restoreAllMocks(); });

describe("the backend's sentences, screen by screen", () => {
  it("are sentences the backend really writes", () => {
    const written = new Set(backendSentences.sentences);
    for (const line of [MESSAGE, WARNING, PAUSED, "New device connected", "Internet paused", "Many Wi-Fi disconnect frames seen"]) expect(written.has(line), line).toBe(true);
  });

  it("Alerts: the title and the technical details", () => {
    render(<Alerts alerts={[alert({ title: "Unusual activity from Espressif smart device" })]} onResolve={vi.fn()} onAlertAction={vi.fn()} />);
    expect(screen.getByRole("heading", { level: 3, name: /^Actividad inusual .*dispositivo inteligente Espressif$/i })).toBeInTheDocument();
    expect(screen.queryByText(/smart device/)).toBeNull();
    const details = screen.getByText("Detalles técnicos").closest("details");
    expect(within(details).getByText(/^Dispositivo inteligente Espressif se (conectó|unió) a tu red\.$/)).toBeInTheDocument();
  });

  it("Home: what needs attention", () => {
    render(<Overview data={{ status: {}, devices: [], alerts: [alert({ title: "Unusual activity from Espressif smart device" })], traffic: {} }} onNavigate={vi.fn()} onSelect={vi.fn()} onOpenReport={vi.fn()} />);
    expect(screen.getByText(/^Actividad inusual .*dispositivo inteligente Espressif$/i)).toBeInTheDocument();
  });

  it("Home: this week, with no \"quiet week\" beside a headline", async () => {
    serve({ "/timeline/weekly-summary": week });
    render(<WeeklySummaryCard />);
    expect(await screen.findByText(/^Esta semana se detuvieron 2 consultas de sitios web peligrosos y se conectó 1 dispositivo nuevo\.$/)).toBeInTheDocument();
    expect(screen.getByText(/dispositivo inteligente Espressif/i)).toBeInTheDocument();
    expect(screen.queryByText(/Una semana tranquila/)).toBeNull();
  });

  it("Home: bedtimes, and a chosen name left alone", () => {
    render(<BedtimeCard bedtime={{ devices: [{ ...plug, summary: "Internet paused", internet_enabled: false }, { ...tablet, summary: "Internet paused", internet_enabled: false }] }} />);
    expect(screen.getByText(PLUG)).toBeInTheDocument();
    expect(screen.getByText("Kids smart device")).toBeInTheDocument();
    expect(screen.getAllByText("Internet en pausa hasta que lo reanudes")).toHaveLength(2);
  });

  it("Home: security checks", () => {
    const { rerender } = render(<SecurityChecksCard vulnerabilities={{ status: "catalog_empty", message: MESSAGE }} />);
    expect(screen.queryByText(MESSAGE)).toBeNull();
    expect(screen.getByText(/cat[aá]logo.*CISA/i, { selector: "p" })).toBeInTheDocument();
    rerender(<SecurityChecksCard vulnerabilities={{ status: "ok", catalog_size: 1, devices: [{ ...plug, status: "catalog_matches", kev_count: 1 }] }} />);
    expect(screen.getByText(PLUG)).toBeInTheDocument();
  });

  it("Live view: recent alerts and why an hour is odd", () => {
    const props = { story: { running: false, step: 0 }, demoAvailable: false, onSelect: vi.fn(), onRunScenario: vi.fn(), onPlayStory: vi.fn(), onAct: vi.fn() };
    const { unmount } = render(<LiveView data={{ devices: [plug], alerts: [alert({ title: "Unusual activity from Espressif smart device" })] }} event={null} {...props} />);
    expect(screen.getByText(/^Actividad inusual .*dispositivo inteligente Espressif$/i)).toBeInTheDocument();
    unmount();
    const explanation = "Espressif smart device sent 48 MB around 3 AM, when it is usually almost idle (about 12 KB).";
    render(<LiveView data={{ devices: [plug], alerts: [] }} event={{ kind: "night_upload", device_id: 7, device: plug, alert: alert(), habits: { explanation, local_hour: 3 } }} {...props} />);
    expect(screen.getByText(/^Dispositivo inteligente Espressif envió 48 MB .*3 a\.m\./)).toBeInTheDocument();
  });

  it("Report card: groups of alerts, the week, the catalog, bedtimes and names", async () => {
    serve({
      "/settings": { household_name: "Casa" },
      "/timeline/weekly-summary": week,
      "/vulnerabilities": { status: "catalog_empty", message: MESSAGE },
      "/bedtime": { devices: [{ ...plug, block_start: "20:30", block_end: "07:00", summary: "x" }, { ...tablet, block_start: null, block_end: null, summary: "Internet paused", internet_enabled: false }, { ...plug, device_id: 9, block_start: null, block_end: null, summary: "Internet paused", internet_enabled: false }] },
    });
    const alerts = [alert({ title: "Unusual activity from Espressif smart device" })];
    render(<ReportCard data={{ status: { security_score: 90 }, devices: [plug, tablet], alerts, traffic: {} }} onClose={vi.fn()} />);
    expect(await screen.findAllByText(/Hora de dormir de Dispositivo inteligente Espressif/)).toHaveLength(1);
    const text = document.body.textContent.replace(/\u00a0/g, " ");
    expect(text).toMatch(/Actividad inusual .*dispositivo inteligente Espressif/i);
    expect(text).toContain("Hora de dormir de Dispositivo inteligente Espressif: todas las noches, de 8:30 p.m. a 7:00 a.m.");
    expect(text).toContain("Kids smart device: Internet en pausa hasta que lo reanudes.");
    expect(text).toContain("Dispositivo inteligente Espressif: Internet en pausa hasta que lo reanudes.");
    expect(text).not.toMatch(/m\.\./);
    expect(text).toMatch(/Se conectó 1 dispositivo nuevo a tu red/);
    expect(text).not.toContain(MESSAGE);
    expect(text.replaceAll("Kids smart device", "")).not.toMatch(/smart device|dangerous|joined|activity/);
  });

  it("Report card: several alerts of one kind, and the kinds that don't fit", async () => {
    const titles = ["Unusual activity from Espressif smart device", "New device waiting for approval", "Suspicious connection: 203.0.113.9", "This device may be using its own encrypted DNS",
      "Many Wi-Fi disconnect frames seen", "Sending more data than usual", "Contacting more websites than usual", "Busier than usual online", "Blocked a dangerous website: bad.example", "New device connected"];
    const alerts = titles.flatMap((title, index) => [alert({ id: index * 2, title }), alert({ id: index * 2 + 1, title })]);
    // One more kind that was seen only once, so both ways of listing a hidden kind are on the page.
    alerts.push(alert({ id: 99, title: "Your internet was down for 5 minutes starting at 9:05 AM", severity: "info", device: null, device_id: null }));
    render(<ReportCard data={{ status: {}, devices: [plug], alerts, traffic: {} }} onClose={vi.fn()} />);
    const text = document.body.textContent;
    expect(text).toContain("Actividad inusual");
    expect(text).toContain("Tu internet estuvo caído");
    for (const title of titles) expect(text, title).not.toContain(title.split(":")[0]);
    expect(text).not.toContain("Your internet was");
  });

  it("Report card: devices that match the catalog, and the tips", async () => {
    const entry = { ...plug, status: "catalog_matches", kev_count: 1 };
    serve({ "/vulnerabilities": { status: "ok", devices: [entry] } });
    render(<ReportCard data={{ status: {}, devices: [plug], alerts: [], traffic: {} }} onClose={vi.fn()} />);
    await screen.findByTestId("report-privacy-security");
    const section = screen.getByTestId("report-privacy-security").textContent;
    expect(section).toMatch(/dispositivo inteligente Espressif/i);
    expect(section).not.toContain("smart device");
    const tips = reportTips({ devices: [plug], extras: { vulnerabilities: { devices: [entry] } } }).join("\n");
    expect(tips.match(/Dispositivo inteligente Espressif/gi)).toHaveLength(2);
    expect(tips).not.toContain("smart device");
  });

  it("tips about trackers, and advice for a device with nothing on the list", () => {
    for (const companies of [[], [{ company: "Google" }]]) {
      const [tip] = reportTips({ extras: { privacy: { devices: [{ ...plug, tracker_requests: 5, companies }] } } });
      expect(tip).toMatch(/dispositivo inteligente Espressif/i);
      expect(tip).not.toContain("smart device");
    }
    expect(vulnerabilitySummary({ status: "ok", kev_count: 0, advice: "CISA lists no recent actively exploited camera issues from NETGEAR." }))
      .toBe("CISA no tiene en su lista problemas recientes de cámaras de NETGEAR que se estén explotando.");
  });

  it("the Wi-Fi alert keeps its own guide, and it says the alert can be harmless", () => {
    render(<Alerts alerts={[alert({ title: "Many Wi-Fi disconnect frames seen", description: "", device: null, device_id: null })]} onResolve={vi.fn()} onAlertAction={vi.fn()} />);
    expect(screen.getByText(/Algo les está diciendo a los dispositivos que se salgan de tu Wi-Fi\. Puede ser normal/)).toBeInTheDocument();
    expect(reportTips({ alerts: [{ title: "Many Wi-Fi disconnect frames seen" }] }).join()).toMatch(/Protected Management Frames/);
  });

  it("Protection, Privacy and What happened: devices by their description", async () => {
    render(<DeviceCoverageList devices={[plug, tablet]} />);
    expect(screen.getByText(PLUG)).toBeInTheDocument();
    expect(screen.getByText("Kids smart device")).toBeInTheDocument();
    serve({ "/privacy/report": { totals: { dns_queries: 10, tracker_requests: 2, companies: 1 }, top_companies: [], devices: [{ ...plug, dns_queries: 10, tracker_requests: 2, companies: [] }] } });
    const privacy = render(<Privacy onNavigate={vi.fn()} onOpenDevice={vi.fn()} />);
    expect((await within(privacy.container).findAllByText(PLUG)).length).toBeGreaterThan(0);
    serve({ "/timeline": { items: [{ id: 1, ts: new Date().toISOString(), kind: "new_device", severity: "info", title: "Espressif smart device joined your network", detail: "", device_id: 7, device_name: "Espressif smart device", device: plug, meta: {} }] } });
    render(<Timeline onOpenDevice={vi.fn()} />);
    expect(await screen.findByRole("button", { name: `Abrir ${PLUG}` })).toBeInTheDocument();
  });

  it("Settings: a warning about this computer", () => {
    render(<ThisComputerSection health={{ status: "degraded", database: "ok", disk: { free_percent: 1 }, warnings: [WARNING] }} backups={[]} refreshSystem={vi.fn()} />);
    expect(screen.queryByText(WARNING)).toBeNull();
    expect(screen.getByText(/disco|espacio/i, { selector: ".notice p" })).toBeInTheDocument();
  });

  it("Check a website: the reason, and twins told apart by their address", async () => {
    serve({ "/dns/check": { domain: "ads.example", blocked: true, overridable: true, needs_confirm: false, category: "ads", explanation: PAUSED }, "/devices": [plug, { ...plug, id: 9, ip: "192.168.1.9" }, tablet] });
    render(<WebsiteCheck initialDomain="ads.example" />);
    fireEvent.click(screen.getByRole("button", { name: "Revisar" }));
    expect(await screen.findByText(/^Este dispositivo está en pausa/)).toBeInTheDocument();
    await screen.findAllByRole("option", { name: "Kids smart device" });
    for (const menu of ["Revisar para", "Permitir para"]) {
      const names = within(screen.getByRole("combobox", { name: menu })).getAllByRole("option").map((option) => option.textContent);
      expect(names).toEqual(expect.arrayContaining([`${PLUG} · 192.168.1.7`, `${PLUG} · 192.168.1.9`, "Kids smart device"]));
    }
  });

  it("a device's bedtime ends with one full stop, also after \"a.m.\"", async () => {
    const policy = { internet_enabled: true, block_start: "20:30", block_end: "07:00" };
    serve({ "/bedtime": { devices: [{ ...plug, ...policy, active_now: true, summary: "Bedtime until 7:00 AM" }] }, "/devices/7/policy": policy });
    const { container } = render(<DeviceBedtime device={plug} policy={policy} />);
    expect(await screen.findByText(/^Hora de dormir hasta las 7:00\sa\.m\.$/)).toBeInTheDocument();
    expect(screen.getByText(/^Todas las noches, de 8:30\sp\.m\. a 7:00\sa\.m\.$/)).toBeInTheDocument();
    expect(screen.getByText("Los sitios que siempre permites se siguen abriendo a la hora de dormir.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Guardar/ }));
    expect(await screen.findByText(/^Hora de dormir guardada: de 8:30\sp\.m\. a 7:00\sa\.m\.$/)).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/m\.\./);
  });
});
