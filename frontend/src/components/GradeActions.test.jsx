import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api }));

import { setLanguage } from "../lib/i18n";
import { GradeActions, gradeActions } from "./GradeActions";

// Shaped exactly like GET /scores/household (backend/monitor/household_grade.py).
const action = (id, title, detail, points_gain, screen, device_id = null) => ({ id, title, detail, points_gain, target: { screen, device_id } });
const grade = (actions, extra = {}) => ({ state: "graded", letter: "C", score: 72, headline: "A few things need attention", components: [], deductions: [], actions, ...extra });
const devices = [
  { id: 1, hostname: "Kids' tablet", is_authorized: 0 },
  { id: 7, hostname: "Hall camera", is_authorized: 1 },
];
const typical = grade([
  action("enable-dns", "Turn on DNS filtering", "Enable DNS filtering so bad domains are blocked.", 12, "dns"),
  action("review-device-1", "Review Unknown device", "Authorize it if it's yours, or block it if you don't recognize it.", 8, "devices", 1),
  action("resolve-critical-alerts", "Resolve 2 critical alerts", "Suspicious connection: investigate, then mark it resolved.", 6, "alerts"),
  action("update-blocklists", "Update blocklists", "The blocklist is over 14 days old.", 4, "blocklists"),
]);

const serve = (answer) => mocks.api.mockImplementation((path) => (path === "/scores/household" ? (answer instanceof Error ? Promise.reject(answer) : Promise.resolve(answer)) : Promise.reject(new Error(`unexpected ${path}`))));

beforeEach(() => { mocks.api.mockReset(); setLanguage("en"); });
afterEach(() => setLanguage("en"));

describe("GradeActions", () => {
  it("shows the appliance's steps, biggest gain first, in plain words with their points", async () => {
    serve(typical);
    render(<GradeActions devices={devices} onNavigate={() => {}} onSelect={() => {}} />);
    const card = await screen.findByTestId("grade-actions");
    expect(within(card).getByRole("heading", { name: "How to raise your grade" })).toBeInTheDocument();
    const rows = within(card).getAllByRole("listitem");
    expect(rows.map((row) => row.querySelector("strong").textContent)).toEqual([
      "Turn on website protection", "Review Kids' tablet", "Deal with 2\u00a0urgent alerts", "Update the blocklists",
    ]);
    expect(rows.map((row) => row.querySelector(".grade-action-points").textContent)).toEqual(["+12\u00a0points", "+8\u00a0points", "+6\u00a0points", "+4\u00a0points"]);
    expect(card).not.toHaveTextContent(/DNS/);
    expect(mocks.api).toHaveBeenCalledWith("/scores/household");
  });

  it("takes each step to the right place: the device itself, or the page that fixes it", async () => {
    serve(typical);
    const onNavigate = vi.fn();
    const onSelect = vi.fn();
    render(<GradeActions devices={devices} onNavigate={onNavigate} onSelect={onSelect} />);
    await screen.findByTestId("grade-actions");
    fireEvent.click(screen.getByRole("button", { name: "Go to Protection: Turn on website protection" }));
    fireEvent.click(screen.getByRole("button", { name: "Open device: Review Kids' tablet" }));
    fireEvent.click(screen.getByRole("button", { name: /^Go to Alerts/ }));
    fireEvent.click(screen.getByRole("button", { name: /^Go to Settings/ }));
    expect(onNavigate.mock.calls.map((call) => call[0])).toEqual(["Protection", "Alerts", "Settings"]);
    expect(onSelect).toHaveBeenCalledWith(devices[0]);
  });

  it("shows at most four steps and says what the rest are worth", async () => {
    serve(grade([
      ...typical.actions,
      action("update-device-7", "Update Hall camera", "Its maker has actively exploited vulnerabilities; install the latest software updates.", 3, "vulnerabilities", 7),
      action("fix-warning-findings", "Fix 1 exposure warning", "Follow the recommendation on each finding.", 2, "findings"),
    ]));
    render(<GradeActions devices={devices} onNavigate={() => {}} />);
    await screen.findByTestId("grade-actions");
    expect(screen.getAllByRole("listitem")).toHaveLength(4);
    expect(screen.getByText("2 more steps are worth +5 points in total.")).toBeInTheDocument();
  });

  it("explains that a new home has no grade yet", async () => {
    serve(grade([typical.actions[1]], { state: "getting_started", letter: null }));
    render(<GradeActions devices={devices} />);
    expect(await screen.findByText("Start with these steps to get your first grade.")).toBeInTheDocument();
    // No handlers were passed, so the card must still render and not throw on click.
    fireEvent.click(screen.getByRole("button", { name: /^Open device/ }));
  });

  it("renders nothing while loading, when the grade is unreachable, or when nothing is left to do", async () => {
    serve(new Error("offline"));
    const { container, unmount } = render(<GradeActions devices={devices} />);
    expect(container).toBeEmptyDOMElement();
    await waitFor(() => expect(mocks.api).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
    unmount();
    serve(grade([], { letter: "A+", score: 100 }));
    const second = render(<GradeActions devices={devices} />);
    await waitFor(() => expect(mocks.api).toHaveBeenCalledTimes(2));
    expect(second.container).toBeEmptyDOMElement();
  });

  it("asks again when the things that feed the grade change", async () => {
    serve(typical);
    const { rerender } = render(<GradeActions devices={devices} refreshKey="72:2:1" />);
    await screen.findByTestId("grade-actions");
    serve(grade([typical.actions[3]], { score: 96, letter: "A" }));
    rerender(<GradeActions devices={devices} refreshKey="96:2:0" />);
    await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(1));
    expect(mocks.api).toHaveBeenCalledTimes(2);
  });

  it("speaks Spanish", async () => {
    setLanguage("es");
    serve(typical);
    render(<GradeActions devices={devices} onNavigate={() => {}} onSelect={() => {}} />);
    expect(await screen.findByText("Cómo subir tu calificación")).toBeInTheDocument();
    expect(screen.getByText("Activa la protección de sitios web")).toBeInTheDocument();
    expect(screen.getByText("Revisa Kids' tablet")).toBeInTheDocument();
    expect(screen.getByText("Atiende 2 alertas urgentes")).toBeInTheDocument();
    expect(screen.getByText("+12 puntos")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Ir a Protección/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Abrir dispositivo/ })).toBeInTheDocument();
  });
});

describe("gradeActions", () => {
  it("re-words every action the appliance can send", () => {
    const all = gradeActions(grade([
      action("check-attention-devices", "Check 1 device that need attention", "Open each device and follow its health advice.", 2, "devices", 7),
      action("resolve-warning-alerts", "Review 3 warning alerts", "Check each warning and resolve the ones that are expected.", 9, "alerts"),
      action("fix-critical-findings", "Fix 1 critical exposure finding", "Open telnet port: close it.", 6, "findings", 7),
      action("update-device-7", "Update Hall camera", "…", 3, "vulnerabilities", 7),
      action("update-cisa-catalog", "Refresh the CISA catalog", "…", 2, "vulnerabilities"),
      action("point-dns", "Point your devices at Home Radar", "…", 4, "dns"),
      action("enable-dns", "Turn on DNS filtering", "…", 12, "dns"),
      action("enable-dns", "Turn on DNS filtering", "…", 12, "settings"), // an older appliance
      action("download-blocklists", "Download blocklists", "…", 8, "blocklists"),
      action("more-improvements", "3 more improvements", "Smaller fixes: …", 5, "devices"),
    ]), devices);
    expect(all.map((item) => [item.title, item.points, item.go?.page || (item.go?.device ? "device" : null)])).toEqual([
      ["Check 1\u00a0device that needs attention", 2, "device"],
      ["Go through 3\u00a0alerts", 9, "Alerts"],
      ["Fix 1\u00a0serious security problem", 6, "device"],
      ["Update Hall camera", 3, "device"],
      ["Refresh the list of known security holes", 2, "Overview"],
      ["Send your devices through Home Radar", 4, "Protection"],
      ["Turn on website protection", 12, "Protection"],
      ["Turn on website protection", 12, "Protection"],
      ["Download the blocklists", 8, "Settings"],
      ["3\u00a0more small improvements", 5, null],
    ]);
    expect(all.every((item) => !/DNS|CISA|exposure finding/.test(`${item.title} ${item.detail}`))).toBe(true);
  });

  it("keeps the appliance's own wording for an action this version doesn't know, and its device name when the device isn't loaded", () => {
    const [unknown, review] = gradeActions(grade([
      action("rotate-wifi-password", "Change your Wi-Fi password", "It has not changed in two years.", 3, "settings"),
      action("review-device-99", "Review Garage sensor", "…", 5, "devices", 99),
    ]), devices);
    expect(unknown).toMatchObject({ title: "Change your Wi-Fi password", detail: "It has not changed in two years.", points: 3, go: { page: "Settings" } });
    expect(review).toMatchObject({ title: "Review Garage sensor", go: { page: "Devices" } });
  });

  it("ignores missing or malformed answers", () => {
    expect(gradeActions(null)).toEqual([]);
    expect(gradeActions({ actions: "nope" })).toEqual([]);
    expect(gradeActions({ actions: [null, 42, {}, action("x", "Zero gain", "", 0, "devices"), { id: "y", title: "No target", points_gain: 2 }] }, null).map((item) => item.title)).toEqual(["No target"]);
  });
});
