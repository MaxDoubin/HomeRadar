import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api", () => ({ api: vi.fn() }));
import { api } from "../api";
import { translateBackend } from "../lib/backendText";
import { setLanguage } from "../lib/i18n";
import { DeviceDrawer } from "./DeviceDrawer";

const start = { label: "Starting point", points: 100, kind: "base", detail: "Every device starts at full health; points come off only for specific, fixable problems.", action: "Review this device and tap Trust if it is yours" };
const malware = { label: "Blocked from known malware sites 1 time", points: -3, kind: "deduction", detail: "In the last 24 hours this device tried to reach known malicious sites 1 time; Home Radar stopped each attempt.", action: "Check what is running on this device and scan it for malware." };
const identification = { label: "partly identified", confidence: 0.62 };
// What GET /devices returned a moment ago: still a clean 100.
const device = {
  id: 5, custom_name: null, friendly_name: null, hostname: null, model: null, display_name: "Espressif smart device", uses_private_address: false,
  vendor: "Espressif", device_type: "iot_device", ip: "192.168.1.137", mac: "24:0A:C4:46:11:02", is_authorized: 0, fingerprint_confidence: 0.62,
  first_seen: new Date().toISOString(), last_seen: new Date().toISOString(), trust_score: 100,
  trust: { score: 100, status: "unreviewed", factors: [start], identification, status_action: start.action },
};
// What GET /devices/5/trust answers after re-scoring.
const rescored = { score: 97, reasons: ["Blocked from known malware sites 1 time: -3"], trust: { score: 97, status: "unreviewed", factors: [start, malware], identification, status_action: start.action } };

let nameReply;
beforeEach(() => {
  nameReply = (body) => Promise.resolve({ ...device, custom_name: body.name, display_name: body.name || device.display_name });
  api.mockReset();
  api.mockImplementation((path, options) => {
    if (path.endsWith("/name")) return nameReply(JSON.parse(options.body));
    if (path.endsWith("/trust")) return Promise.resolve(rescored);
    if (path.endsWith("/habits")) return Promise.resolve({ status: "learning", samples: 5, samples_needed: 48 });
    if (path.endsWith("/policy")) return Promise.resolve({ internet_enabled: true, blocked_domains: [] });
    if (path.includes("/traffic?")) return Promise.resolve([]);
    if (path.endsWith("/findings")) return Promise.resolve([{ id: 1, severity: "critical", title: "Telnet management exposed", description: "Telnet sends administration credentials without encryption.", recommendation: "Disable Telnet and use SSH or the vendor's encrypted management interface." }]);
    if (path.includes("/vulnerabilities")) return Promise.resolve({ status: "error" });
    if (path === "/bedtime") return Promise.resolve({ devices: [] });
    return Promise.resolve({});
  });
});
afterEach(() => setLanguage("en"));

const open = (props = {}) => render(<DeviceDrawer device={device} onClose={() => {}} onUpdate={() => {}} {...props} />);

describe("DeviceDrawer trust", () => {
  it("shows the re-scored breakdown, and the numbers add up", async () => {
    open();
    expect(screen.getAllByText("No problems seen").length).toBeGreaterThan(0);
    await waitFor(() => expect(screen.getByText("Blocked from known malware sites 1 time")).toBeInTheDocument());
    const lines = [...document.querySelectorAll(".trust-line")].map((line) => line.textContent);
    expect(lines).toEqual(["Starting point100", "Blocked from known malware sites 1 time−3", "Trust score97 / 100"]);
    // The header and overview follow the fresh score instead of the list's stale 100.
    expect(screen.queryByText("No problems seen")).toBeNull();
    expect(screen.getAllByText("Minor issues")).toHaveLength(2);
    expect(document.querySelectorAll(".trust-number")).toHaveLength(2);
    expect(document.querySelector(".trust-number").textContent).toBe("97");
    expect(screen.getByText("Partly identified (62% confident)")).toBeInTheDocument();
    expect(screen.getByText(/It can't tell whose device this is\. Review this device and tap Trust if it is yours\./)).toBeInTheDocument();
  });

  it("keeps the stored breakdown when the trust request fails", async () => {
    api.mockImplementation((path) => (path.endsWith("/trust") ? Promise.reject(new Error("offline")) : Promise.resolve([])));
    open();
    await waitFor(() => expect(api).toHaveBeenCalledWith("/devices/5/trust"));
    expect([...document.querySelectorAll(".trust-line")].at(-1).textContent).toBe("Trust score100 / 100");
    expect(screen.queryByText("Couldn't load the trust details right now.")).toBeNull();
  });

  it("translates the backend's factors and findings into Spanish", async () => {
    setLanguage("es");
    open();
    expect(screen.getByRole("heading", { name: "Dispositivo inteligente Espressif" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("Se le bloqueó la entrada a sitios de malware conocidos 1 vez")).toBeInTheDocument());
    expect(await screen.findByText("Administración por Telnet expuesta")).toBeInTheDocument();
    expect(screen.getByText("Identificado en parte (62% de certeza)")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/Starting point|Telnet management exposed|Review this device/);
  });
});

describe("DeviceDrawer what to block", () => {
  it("closes and opens the Protection page from Set up protection", async () => {
    const answer = api.getMockImplementation();
    api.mockImplementation((path, options) => (path === "/devices/5/dns/categories"
      ? Promise.resolve({ device_id: 5, person: null, protection_on: false, categories: [{ id: "gambling", mode: "inherit", effective_enabled: false, list_state: "ready" }] })
      : answer(path, options)));
    const onClose = vi.fn();
    const onNavigate = vi.fn();
    open({ onClose, onNavigate });
    await userEvent.click(await screen.findByRole("button", { name: "Set up protection" }));
    expect(onClose).toHaveBeenCalled();
    expect(onNavigate).toHaveBeenCalledWith("Protection");
  });
});

describe("DeviceDrawer address", () => {
  it("says why a device has no address instead of leaving the line empty", async () => {
    render(<DeviceDrawer device={{ ...device, ip: null }} onClose={() => {}} />);
    expect(await screen.findByText("Not known right now. Another device has its old address.")).toBeInTheDocument();
  });
  it("says that always-allowed websites still open at bedtime", async () => {
    render(<DeviceDrawer device={device} onClose={() => {}} />);
    expect(await screen.findByText(/Websites you always allow still open at bedtime\./)).toBeInTheDocument();
  });
});

describe("DeviceDrawer rename", () => {
  it("saves a family name through PATCH /devices/{id}/name and returns focus", async () => {
    const onUpdate = vi.fn();
    open({ onUpdate });
    const rename = screen.getByRole("button", { name: "Rename" });
    await userEvent.click(rename);
    const input = screen.getByLabelText("Device name");
    expect(input).toHaveFocus();
    expect(input).toHaveValue("Espressif smart device");
    expect(input).toHaveAttribute("maxlength", "40");
    await userEvent.clear(input);
    await userEvent.type(input, "  Porch plug {Enter}");
    await waitFor(() => expect(onUpdate).toHaveBeenCalledWith(expect.objectContaining({ custom_name: "Porch plug" })));
    expect(api).toHaveBeenCalledWith("/devices/5/name", { method: "PATCH", body: JSON.stringify({ name: "Porch plug" }) });
    expect(screen.getByText("Name saved.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Rename" })).toHaveFocus();
  });

  it("goes back to the automatic name by sending null", async () => {
    const onUpdate = vi.fn();
    render(<DeviceDrawer device={{ ...device, custom_name: "Porch plug", display_name: "Porch plug" }} onClose={() => {}} onUpdate={onUpdate} />);
    expect(screen.getByRole("heading", { name: "Porch plug" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Rename" }));
    expect(screen.getByLabelText("Device name")).toHaveValue("Porch plug");
    await userEvent.click(screen.getByRole("button", { name: "Use the automatic name" }));
    await waitFor(() => expect(onUpdate).toHaveBeenCalled());
    expect(api).toHaveBeenCalledWith("/devices/5/name", { method: "PATCH", body: JSON.stringify({ name: null }) });
    expect(screen.getByText("Back to the automatic name.")).toBeInTheDocument();
  });

  it("explains a rejected name and keeps the form open", async () => {
    nameReply = () => Promise.reject(Object.assign(new Error("Device names can be at most 40 characters."), { status: 422 }));
    const onUpdate = vi.fn();
    open({ onUpdate });
    await userEvent.click(screen.getByRole("button", { name: "Rename" }));
    await userEvent.click(screen.getByRole("button", { name: "Save name" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That name can't be used. Keep it under 40 characters.");
    expect(screen.getByLabelText("Device name")).toBeInTheDocument();
    expect(onUpdate).not.toHaveBeenCalled();
  });

  it("Escape closes the rename form, not the drawer", async () => {
    const onClose = vi.fn();
    open({ onClose });
    await userEvent.click(screen.getByRole("button", { name: "Rename" }));
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByLabelText("Device name")).toBeNull();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Rename" })).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("is translated to Spanish", async () => {
    setLanguage("es");
    open();
    await userEvent.click(screen.getByRole("button", { name: "Cambiar nombre" }));
    expect(screen.getByLabelText("Nombre del dispositivo")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Guardar nombre" })).toBeInTheDocument();
  });
});

describe("DeviceDrawer blocked websites", () => {
  it.each([
    ["en", "Blocked websites, separated by commas", "Save", "988lifeline.org is always reachable, so it can't be blocked. Nothing was saved. Remove it, then save again."],
    ["es", "Sitios web bloqueados, separados por comas", "Guardar", "988lifeline.org siempre está disponible, así que no se puede bloquear. No se guardó nada. Quítalo y guarda de nuevo."],
  ])("announces why help can't be blocked and what to do (%s)", async (language, label, save, message) => {
    setLanguage(language);
    const answer = api.getMockImplementation();
    api.mockImplementation((path, options) => (options?.method === "PUT" && path.endsWith("/policy")
      ? Promise.reject(new Error(translateBackend("988lifeline.org is always reachable, so it can't be blocked. Nothing was saved. Remove it, then save again.")))
      : answer(path, options)));
    open();
    const field = await screen.findByLabelText(label);
    fireEvent.change(field, { target: { value: "game.example, 988lifeline.org" } });
    fireEvent.click(within(field.closest("section")).getByRole("button", { name: save }));
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
    expect(field).toHaveAccessibleDescription(message);
    expect(field).toHaveValue("game.example, 988lifeline.org");
  });
});

describe("DeviceDrawer forget", () => {
  it("removes a device only after a second tap", async () => {
    const onForget = vi.fn();
    open({ onForget });
    await userEvent.click(screen.getByRole("button", { name: "Forget this device" }));
    expect(api).not.toHaveBeenCalledWith("/devices/5", expect.anything());
    expect(screen.getByRole("button", { name: "Keep it" })).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Keep it" }));
    expect(screen.getByRole("button", { name: "Forget this device" })).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Forget this device" }));
    await userEvent.click(screen.getByRole("button", { name: "Forget it" }));
    expect(api).toHaveBeenCalledWith("/devices/5", { method: "DELETE" });
    await waitFor(() => expect(onForget).toHaveBeenCalled());
  });
});
