import React, { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { setShortcutsEnabled, useShortcuts } from "./useShortcuts";
import { ShortcutsHelp } from "../components/ShortcutsHelp";
import { setLanguage } from "../lib/i18n";

function Harness({ page = "Overview", onNavigate, onScan }) {
  const [help, setHelp] = useState(false);
  useShortcuts({ page, onNavigate, onScan, onHelp: () => setHelp(true) });
  return <div className="content">
    <button>outside</button>
    <div className="search"><input aria-label="Search devices" /></div>
    <textarea aria-label="notes" />
    <select aria-label="pick"><option>one</option></select>
    <div role="textbox" aria-label="custom" tabIndex={0} />
    {help && <ShortcutsHelp onClose={() => setHelp(false)} />}
  </div>;
}

const setup = (props = {}) => {
  const onNavigate = vi.fn();
  const onScan = vi.fn();
  render(<Harness onNavigate={onNavigate} onScan={onScan} {...props} />);
  return { onNavigate, onScan, user: userEvent.setup() };
};

afterEach(() => { vi.useRealTimers(); act(() => { setLanguage("en"); setShortcutsEnabled(true); }); });

describe("useShortcuts", () => {
  it("navigates with g then a letter", async () => {
    const { onNavigate, onScan, user } = setup();
    await user.keyboard("gh");
    await user.keyboard("gd");
    await user.keyboard("ga");
    await user.keyboard("gf");
    await user.keyboard("gp");
    await user.keyboard("gs");
    expect(onNavigate.mock.calls.map((call) => call[0])).toEqual(["Overview", "Devices", "Alerts", "Family", "Protection", "Settings"]);
    expect(onScan).not.toHaveBeenCalled(); // "g s" is Settings, not a scan
  });

  it("runs a scan with s, and drops an unknown or late second key", async () => {
    const { onNavigate, onScan, user } = setup();
    await user.keyboard("s");
    expect(onScan).toHaveBeenCalledTimes(1);
    await user.keyboard("gx");
    await user.keyboard("d");
    expect(onNavigate).not.toHaveBeenCalled();
    vi.useFakeTimers();
    fireEvent.keyDown(document.body, { key: "g" });
    vi.advanceTimersByTime(5000);
    fireEvent.keyDown(document.body, { key: "d" });
    expect(onNavigate).not.toHaveBeenCalled();
  });

  it("focuses the device search with / only on Devices", async () => {
    const first = setup({ page: "Overview" });
    await first.user.keyboard("/");
    expect(screen.getByRole("textbox", { name: "Search devices" })).not.toHaveFocus();
    document.body.innerHTML = "";
    const second = setup({ page: "Devices" });
    await second.user.keyboard("/");
    expect(screen.getByRole("textbox", { name: "Search devices" })).toHaveFocus();
    expect(screen.getByRole("textbox", { name: "Search devices" })).toHaveValue(""); // the "/" is not typed
  });

  it("ignores keys while typing in inputs, textareas and selects, and with modifiers", async () => {
    const { onNavigate, onScan, user } = setup();
    for (const field of [screen.getByRole("textbox", { name: "Search devices" }), screen.getByRole("textbox", { name: "notes" }), screen.getByRole("combobox", { name: "pick" }), screen.getByRole("textbox", { name: "custom" })]) {
      field.focus();
      await user.keyboard("sgd?");
    }
    expect(screen.getByRole("textbox", { name: "Search devices" })).toHaveValue("sgd?");
    fireEvent.keyDown(document.body, { key: "s", ctrlKey: true });
    fireEvent.keyDown(document.body, { key: "s", metaKey: true });
    expect(onScan).not.toHaveBeenCalled();
    expect(onNavigate).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("opens the help with ?, pauses shortcuts while it is open, and closes on Escape", async () => {
    const { onNavigate, onScan, user } = setup();
    screen.getByRole("button", { name: "outside" }).focus();
    await user.keyboard("?");
    const dialog = screen.getByRole("dialog", { name: "Keyboard shortcuts" });
    expect(dialog).toHaveTextContent("Go to Devices");
    expect(dialog).toHaveTextContent("Run a scan");
    await user.keyboard("s");
    await user.keyboard("gd");
    expect(onScan).not.toHaveBeenCalled();
    expect(onNavigate).not.toHaveBeenCalled();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.keyboard("s");
    expect(onScan).toHaveBeenCalledTimes(1);
  });

  it("keeps focus inside the help dialog and gives it back on close", async () => {
    const { user } = setup();
    const opener = screen.getByRole("button", { name: "outside" });
    opener.focus();
    await user.keyboard("?");
    const dialog = screen.getByRole("dialog", { name: "Keyboard shortcuts" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(dialog).toContainElement(document.activeElement);
    for (let presses = 0; presses < 6; presses += 1) {
      await user.tab();
      expect(dialog).toContainElement(document.activeElement);
    }
    await user.keyboard("{Escape}");
    expect(opener).toHaveFocus();
  });

  it("can be switched off, leaving only ? working, and remembers the choice", async () => {
    const { onNavigate, onScan, user } = setup();
    await user.keyboard("?");
    await user.click(screen.getByRole("checkbox", { name: "Use keyboard shortcuts" }));
    expect(screen.getByRole("status")).toHaveTextContent("Shortcuts are off");
    expect(window.localStorage.getItem("homeradar-shortcuts")).toBe("off");
    await user.keyboard("{Escape}");
    await user.keyboard("s");
    await user.keyboard("gd");
    expect(onScan).not.toHaveBeenCalled();
    expect(onNavigate).not.toHaveBeenCalled();
    await user.keyboard("?");
    await user.click(screen.getByRole("checkbox", { name: "Use keyboard shortcuts" }));
    expect(window.localStorage.getItem("homeradar-shortcuts")).toBeNull();
    await user.keyboard("{Escape}");
    await user.keyboard("s");
    expect(onScan).toHaveBeenCalledTimes(1);
  });

  it("shows the help in Spanish", async () => {
    const { user } = setup();
    act(() => { setLanguage("es"); });
    await user.keyboard("?");
    const dialog = screen.getByRole("dialog", { name: "Atajos de teclado" });
    expect(dialog).toHaveTextContent("Ir a Dispositivos");
    expect(dialog).toHaveTextContent("Hacer un escaneo");
    expect(dialog).toHaveTextContent("y luego");
  });
});
