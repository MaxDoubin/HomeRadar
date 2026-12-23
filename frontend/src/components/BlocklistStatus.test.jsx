import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BlocklistStatus, blocklistState } from "./BlocklistStatus";
import { setLanguage } from "../lib/i18n";

afterEach(() => { cleanup(); setLanguage("en"); });

// The shape GET /dashboard returns under "blocklists" (backend/monitor/blocklist_status.py).
const detail = (over = {}) => ({ state: "ready", domain_count: 1500, last_success_at: "2026-12-01T00:00:00+00:00", last_error: null, stale: false, auto_update: true, sources: [], ...over });

describe("blocklistState", () => {
  it("falls back to the count when there is no status info", () => {
    expect(blocklistState({ status: { blocklist_domains: 0 } }).state).toBe("never_downloaded");
    expect(blocklistState({}).state).toBe("never_downloaded");
    expect(blocklistState({ status: { blocklist_domains: 12 } })).toEqual({ state: "ready", count: 12, stale: false });
  });
  it("reads the backend's status object and the live status string", () => {
    expect(blocklistState({ blocklists: detail({ state: "updating" }) }).state).toBe("updating");
    expect(blocklistState({ blocklists: detail({ state: "failed", domain_count: 0 }) }).state).toBe("failed");
    expect(blocklistState({ status: { blocklist_status: "failed", blocklist_domains: 9 } }).state).toBe("failed");
  });
  it("lets the live status win over the older /dashboard object", () => {
    const data = { status: { blocklist_status: "ready", blocklist_domains: 40 }, blocklists: detail({ state: "never_downloaded", domain_count: 0 }) };
    expect(blocklistState(data)).toEqual({ state: "ready", count: 40, stale: false });
  });
  it("ignores states it does not know", () => {
    expect(blocklistState({ status: { blocklist_status: "sparkling", blocklist_domains: 3 } }).state).toBe("ready");
  });
  it("never claims ready with zero domains", () => {
    expect(blocklistState({ blocklists: detail({ domain_count: 0 }), status: { blocklist_domains: 0 } }).state).toBe("never_downloaded");
  });
  it("reports off when filtering is switched off, even with lists loaded", () => {
    expect(blocklistState({ status: { dns_enabled: false, blocklist_status: "ready", blocklist_domains: 277782 } }).state).toBe("off");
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
  it("says nothing before the first dashboard payload", () => {
    const { container } = render(<BlocklistStatus data={{ status: {} }} loaded={false} onOpenSettings={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });
  it("shows the domain count when ready", () => {
    render(<BlocklistStatus data={{ status: { blocklist_domains: 1500, dns_enabled: true }, blocklists: detail() }} onOpenSettings={() => {}} />);
    expect(screen.getByText(`Blocking ${(1500).toLocaleString()} known bad domains`)).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });
  it("does not claim to block anything while protection is off", async () => {
    const onOpenProtection = vi.fn();
    render(<BlocklistStatus data={{ status: { blocklist_domains: 277782, blocklist_status: "ready", dns_enabled: false }, blocklists: detail({ domain_count: 277782 }) }} onOpenSettings={() => {}} onOpenProtection={onOpenProtection} />);
    expect(screen.queryByText(/^Blocking/)).toBeNull();
    expect(screen.getByText(/Protection is off\. Nothing is being blocked\./)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "See Protection: Open the Protection page" }));
    expect(onOpenProtection).toHaveBeenCalledTimes(1);
  });
  it("mentions a list that has gone stale", () => {
    render(<BlocklistStatus data={{ status: { blocklist_domains: 1500 }, blocklists: detail({ stale: true }) }} onOpenSettings={() => {}} />);
    expect(screen.getByText(/hasn't been refreshed in a while/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Open Settings/ })).toBeInTheDocument();
  });
  it("shows updating without a settings link", () => {
    render(<BlocklistStatus data={{ blocklists: detail({ state: "updating" }) }} onOpenSettings={() => {}} />);
    expect(screen.getByText("Updating blocklists…")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });
  it("shows a failure with a way to Settings", () => {
    render(<BlocklistStatus data={{ blocklists: detail({ state: "failed" }), status: { blocklist_domains: 40 } }} onOpenSettings={() => {}} />);
    expect(screen.getByText(/Blocklist update failed/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Open Settings/ })).toBeInTheDocument();
  });
  it("is translated to Spanish", () => {
    setLanguage("es");
    render(<BlocklistStatus data={{ blocklists: detail({ state: "failed" }) }} onOpenSettings={() => {}} />);
    expect(screen.getByText(/No se pudieron actualizar las listas de bloqueo/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Abrir Configuración/ })).toBeInTheDocument();
    cleanup();
    render(<BlocklistStatus data={{ status: { dns_enabled: false, blocklist_domains: 5 } }} onOpenProtection={() => {}} />);
    expect(screen.getByText(/La protección está desactivada/)).toBeInTheDocument();
  });
});
