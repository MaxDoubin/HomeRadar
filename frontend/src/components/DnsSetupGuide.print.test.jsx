import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../lib/protectionApi", () => ({ getProtectionSetup: vi.fn() }));
import { DnsSetupGuide } from "./DnsSetupGuide";
import { setLanguage } from "../lib/i18n";
import es from "../i18n/es/print-setup";

const KEYS = ["windows", "macos", "ios", "android", "chromeos", "game_consoles"];
const setup = {
  recommended_dns: "192.168.1.50",
  router_steps: ["Open your router page", "Set the DNS server"],
  os_steps: Object.fromEntries(KEYS.map((key) => [key, [`${key} step one`, `${key} step two`]])),
  isp_notes: [],
};

afterEach(() => { cleanup(); setLanguage("en"); document.body.className = ""; vi.unstubAllGlobals(); });

async function openSheet(props = { setup }, name = "Print setup instructions") {
  const print = vi.fn();
  vi.stubGlobal("print", print);
  const view = render(<DnsSetupGuide {...props} />);
  await userEvent.click(screen.getByRole("button", { name }));
  return { ...view, print, sheet: screen.getByTestId("dns-print-sheet") };
}

describe("DnsSetupGuide print sheet", () => {
  it("renders the address, router steps and every device section, not just the selected tab", async () => {
    const { sheet } = await openSheet();
    expect(sheet.parentElement).toBe(document.body);
    expect(sheet.querySelector(".dns-print-address")).toHaveTextContent("192.168.1.50");
    expect(within(sheet).getByText("Open your router page")).toBeInTheDocument();
    const sections = [...sheet.querySelectorAll(".dns-print-device")];
    expect(sections.map((node) => node.dataset.device)).toEqual(KEYS);
    for (const key of KEYS) {
      expect(within(sheet).getByText(`${key} step one`)).toBeInTheDocument();
      expect(within(sheet).getByText(`${key} step two`)).toBeInTheDocument();
    }
    // The on-screen tab panel still shows only the selected device.
    expect(within(screen.getByRole("tabpanel")).queryByText("android step one")).toBeNull();
  });

  it("asks for the old DNS setting to be written down, on the page and on paper", async () => {
    const { sheet } = await openSheet();
    // Only shown twice when both copies are there: the guide itself and the sheet beside the router.
    expect(screen.getAllByText(/write down the DNS setting it has now\. If this computer is ever off, websites stop opening/)).toHaveLength(2);
    expect(within(sheet).getByText(/put the old setting back/)).toBeInTheDocument();
  });

  it("says so when a device has no steps", async () => {
    const { sheet } = await openSheet({ setup: { ...setup, os_steps: { windows: ["only windows"] } } });
    expect(sheet.querySelectorAll(".dns-print-device")).toHaveLength(KEYS.length);
    expect(within(sheet).getAllByText("No steps available for this kind of device.")).toHaveLength(KEYS.length - 1);
  });

  it("mounts the sheet and the print class only while printing", async () => {
    const print = vi.fn(() => {
      expect(document.body.classList.contains("printing-dns-setup")).toBe(true);
      expect(document.querySelectorAll(".dns-print-device")).toHaveLength(KEYS.length);
    });
    vi.stubGlobal("print", print);
    render(<DnsSetupGuide setup={setup} />);
    expect(document.querySelector(".dns-print-sheet")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Print setup instructions" }));
    expect(print).toHaveBeenCalledTimes(1);
    act(() => { window.dispatchEvent(new Event("afterprint")); });
    expect(document.body.classList.contains("printing-dns-setup")).toBe(false);
    expect(document.querySelector(".dns-print-sheet")).toBeNull();
  });

  it("cleans up if the guide unmounts mid-print", async () => {
    const { unmount } = await openSheet();
    unmount();
    expect(document.querySelector(".dns-print-sheet")).toBeNull();
    expect(document.body.classList.contains("printing-dns-setup")).toBe(false);
  });

  it("translates the new strings to Spanish", async () => {
    setLanguage("es");
    const { sheet } = await openSheet({ setup }, es["Print setup instructions"]);
    expect(within(sheet).getByText(es["Home Radar setup instructions"])).toBeInTheDocument();
    expect(within(sheet).getByText(es["Game consoles"])).toBeInTheDocument();
  });

  it("prints the appliance's own steps in Spanish, with the address in place", async () => {
    setLanguage("es");
    const real = { ...setup, router_steps: ["Find the DNS settings. They are usually under Internet, WAN, LAN or DHCP."], os_steps: { ...setup.os_steps, ios: ["Add 192.168.1.50 and tap Save."] } };
    const { sheet } = await openSheet({ setup: real }, es["Print setup instructions"]);
    expect(within(sheet).getByText("Busca la configuración de DNS. Suele estar en Internet, WAN, LAN o DHCP.")).toBeInTheDocument();
    expect(within(sheet).getByText("Agrega 192.168.1.50 y toca Guardar.")).toBeInTheDocument();
  });
});
