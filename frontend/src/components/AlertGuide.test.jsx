import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

vi.mock("../api", () => ({ api: vi.fn() }));
import { api } from "../api";
import { AlertGuide, isSafeAction, serverActions } from "./AlertGuide";
import { setLanguage } from "../lib/i18n";

const path = "/devices/5/authorization";
const quarantine = (actions) => ({
  id: 9, device_id: 5, title: "New device waiting for approval", description: "x", severity: "medium",
  actions: actions || [
    { id: "approve", label: "Approve", method: "PATCH", path, body: { state: 1 } },
    { id: "block", label: "Block", method: "PATCH", path, body: { state: 2 } },
  ],
});

describe("AlertGuide server-provided actions", () => {
  beforeEach(() => { api.mockReset(); api.mockResolvedValue({}); setLanguage("en"); });
  afterEach(() => setLanguage("en"));

  it("only accepts /devices/ and /alerts/ paths with a write method", () => {
    const ok = { label: "Go", method: "PATCH", path: "/alerts/3" };
    expect(isSafeAction(ok)).toBe(true);
    expect(isSafeAction({ ...ok, path: "/settings/reset" })).toBe(false);
    expect(isSafeAction({ ...ok, path: "https://evil.example/devices/1" })).toBe(false);
    expect(isSafeAction({ ...ok, path: "/devices/../settings" })).toBe(false);
    expect(isSafeAction({ ...ok, path: "/devices" })).toBe(false);
    expect(isSafeAction({ ...ok, path: "/devices/5/authorization" })).toBe(true);
    for (const bad of ["/devices/5/authorization?x=1", "/devices/5#x", "/devices/%2e%2e/settings", "//evil.example/devices/1", "/devices/5/a/b", "/devices/abc", "/alerts/3/", "/devices/5/Authorization", " /alerts/3"]) {
      expect(isSafeAction({ ...ok, path: bad }), bad).toBe(false);
    }
    expect(isSafeAction({ ...ok, label: "   " })).toBe(false);
    expect(isSafeAction({ ...ok, method: "GET" })).toBe(false);
    expect(isSafeAction({ ...ok, label: "" })).toBe(false);
    expect(serverActions({ actions: "nope" })).toEqual([]);
    expect(serverActions(null)).toEqual([]);
  });

  it("approves in one tap, then refreshes through onResolve and confirms success", async () => {
    const onResolve = vi.fn().mockResolvedValue();
    const onAct = vi.fn();
    render(<AlertGuide alert={quarantine()} onAct={onAct} onResolve={onResolve} />);
    const approve = screen.getByRole("button", { name: "Approve" });
    expect(approve).toHaveClass("primary");
    expect(screen.getByRole("button", { name: "Block" })).toHaveClass("danger-button");
    // The generic buttons are replaced, not duplicated.
    expect(screen.queryByRole("button", { name: "Block this device" })).toBeNull();
    fireEvent.click(approve);
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Device approved."));
    expect(api).toHaveBeenCalledTimes(1);
    expect(api).toHaveBeenCalledWith(path, { method: "PATCH", body: JSON.stringify({ state: 1 }) });
    expect(onResolve).toHaveBeenCalledWith(9);
    expect(onAct).not.toHaveBeenCalled();
  });

  it("asks for confirmation before blocking, and cancel does nothing", async () => {
    const onResolve = vi.fn();
    render(<AlertGuide alert={quarantine()} onResolve={onResolve} />);
    fireEvent.click(screen.getByRole("button", { name: "Block" }));
    expect(api).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(api).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Block" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, block it" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Device blocked."));
    expect(api).toHaveBeenCalledWith(path, { method: "PATCH", body: JSON.stringify({ state: 2 }) });
    expect(onResolve).toHaveBeenCalledWith(9);
  });

  it("says that a block waits for protection when protection is off", async () => {
    api.mockResolvedValue({ id: 5, is_authorized: 2, protection_on: false });
    render(<AlertGuide alert={quarantine()} onResolve={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Block" }));
    expect(screen.getByText(/^Block this device\? .* while it uses Home Radar/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Yes, block it" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Marked as blocked. This takes effect once protection is on."));
  });

  it("shows the error and does not refresh when the call fails", async () => {
    api.mockRejectedValue(new Error("Router said no"));
    const onResolve = vi.fn();
    render(<AlertGuide alert={quarantine()} onResolve={onResolve} />);
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Router said no"));
    expect(onResolve).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
  });

  it("drops actions with disallowed paths and keeps the generic buttons when none remain", () => {
    const bad = [{ id: "approve", label: "Approve", method: "PATCH", path: "/settings/wipe", body: {} }];
    render(<AlertGuide alert={{ ...quarantine(bad), title: "New device joined" }} onAct={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(api).not.toHaveBeenCalled();
  });

  it("takes the family to the place where the email password is typed", () => {
    const onNavigate = vi.fn();
    const lost = { id: 4, device_id: null, title: "Type your email password again", severity: "info" };
    const { unmount } = render(<AlertGuide alert={lost} onNavigate={onNavigate} />);
    fireEvent.click(screen.getByRole("button", { name: "Go to Weekly email" }));
    expect(onNavigate).toHaveBeenCalledWith("Settings", "email");
    unmount();
    render(<AlertGuide alert={quarantine()} onNavigate={onNavigate} />);
    expect(screen.queryByRole("button", { name: "Go to Weekly email" })).toBeNull();
  });

  it("offers no buttons when the server says the decision was already made", () => {
    render(<AlertGuide alert={{ id: 3, device_id: 5, title: "New device waiting for approval", actions: [] }} onAct={vi.fn()} onResolve={vi.fn()} />);
    expect(screen.getByText("What to do")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("translates known labels to Spanish", () => {
    setLanguage("es");
    render(<AlertGuide alert={quarantine()} />);
    expect(screen.getByRole("button", { name: "Aprobar" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Bloquear" }));
    expect(screen.getByRole("button", { name: "Sí, bloquearlo" })).toBeInTheDocument();
    expect(screen.getByText("¿Bloquear este dispositivo? Los sitios web y la mayoría de las apps dejarán de funcionar en él mientras use Home Radar. Seguirá conectado a tu Wi-Fi.")).toBeInTheDocument();
  });
});
