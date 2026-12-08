import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BlocklistStatus, blocklistState } from "./BlocklistStatus";
import { setLanguage } from "../lib/i18n";

afterEach(() => { cleanup(); setLanguage("en"); });

describe("blocklistState", () => {
  it("falls back to the count when there is no status info", () => {
    expect(blocklistState({ status: { blocklist_domains: 0 } }).state).toBe("never_downloaded");
    expect(blocklistState({}).state).toBe("never_downloaded");
    expect(blocklistState({ status: { blocklist_domains: 12 } })).toEqual({ state: "ready", count: 12 });
  });
  it("reads a status string, a state object, or health flags", () => {
    expect(blocklistState({ blocklists: { status: "updating" } }).state).toBe("updating");
    expect(blocklistState({ blocklists: { status: { state: "failed" } } }).state).toBe("failed");
    expect(blocklistState({ status: { blocklist_status: "failed", blocklist_domains: 9 } }).state).toBe("failed");
    expect(blocklistState({ health: { updating: true, ready: true } }).state).toBe("updating");
    expect(blocklistState({ health: { blocklists: { never_downloaded: true } } }).state).toBe("never_downloaded");
  });
  it("never claims ready with zero domains", () => {
    expect(blocklistState({ blocklists: { status: "ready" }, status: { blocklist_domains: 0 } }).state).toBe("never_downloaded");
  });
});

describe("BlocklistStatus", () => {
  it("never shows the old endless loading text when the count is 0", async () => {
    const onOpenSettings = vi.fn();
    render(<BlocklistStatus data={{ status: { blocklist_domains: 0 } }} onOpenSettings={onOpenSettings} />);
    expect(screen.getByText(/Blocklists not downloaded yet/)).toBeInTheDocument();
    expect(screen.queryByText(/Loading blocklists/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Open Settings/ }));
    expect(onOpenSettings).toHaveBeenCalledTimes(1);
  });
  it("shows the domain count when ready", () => {
    render(<BlocklistStatus data={{ status: { blocklist_domains: 1500 }, blocklists: { status: "ready" } }} onOpenSettings={() => {}} />);
    expect(screen.getByText(`Blocking ${(1500).toLocaleString()} known bad domains`)).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });
  it("shows updating without a settings link", () => {
    render(<BlocklistStatus data={{ blocklists: { status: "updating" } }} onOpenSettings={() => {}} />);
    expect(screen.getByText("Updating blocklists…")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });
  it("shows a failure with a way to Settings", () => {
    render(<BlocklistStatus data={{ blocklists: { status: "failed" }, status: { blocklist_domains: 40 } }} onOpenSettings={() => {}} />);
    expect(screen.getByText(/Blocklist update failed/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Open Settings/ })).toBeInTheDocument();
  });
  it("is translated to Spanish", () => {
    setLanguage("es");
    render(<BlocklistStatus data={{ blocklists: { status: "failed" } }} onOpenSettings={() => {}} />);
    expect(screen.getByText(/No se pudieron actualizar las listas de bloqueo/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Abrir Configuración/ })).toBeInTheDocument();
  });
});
