import React from "react";
import { t } from "../lib/i18n";

const KNOWN = ["never_downloaded", "updating", "ready", "failed"];

// Works out an honest blocklist state from whatever the dashboard payload offers.
// Accepts data.blocklists.status (string or { state }), data.status.blocklist_status,
// or boolean health flags; falls back to the domain count alone.
export function blocklistState(data = {}) {
  const count = Number(data.status?.blocklist_domains ?? data.blocklists?.domains ?? data.blocklists?.count) || 0;
  const sources = [data.blocklists?.status, data.blocklists?.state, data.blocklists, data.status?.blocklist_status, data.status?.blocklists, data.health?.blocklists, data.health];
  let state = null;
  for (const source of sources) {
    if (!source) continue;
    if (typeof source === "string") { if (KNOWN.includes(source)) { state = source; break; } continue; }
    if (typeof source !== "object") continue;
    const named = source.state ?? source.status;
    if (typeof named === "string" && KNOWN.includes(named)) { state = named; break; }
    // Flags: transient/problem states win over "ready".
    const flag = ["updating", "failed", "never_downloaded", "ready"].find((key) => source[key] === true);
    if (flag) { state = flag; break; }
  }
  if (!state) state = count > 0 ? "ready" : "never_downloaded";
  if (state === "ready" && count === 0) state = "never_downloaded";
  return { state, count };
}

export function BlocklistStatus({ data, onOpenSettings }) {
  const { state, count } = blocklistState(data);
  if (state === "ready") return <small data-blocklist-state="ready">{t("Blocking {count} known bad domains", { count: count.toLocaleString() })}</small>;
  if (state === "updating") return <small data-blocklist-state="updating" role="status">{t("Updating blocklists…")}</small>;
  const label = state === "failed" ? t("Blocklist update failed") : t("Blocklists not downloaded yet");
  return <small data-blocklist-state={state}>
    {label}
    {onOpenSettings && <> <button type="button" className="link-button" onClick={onOpenSettings} aria-label={t("Open Settings to manage blocklists")}>{t("Open Settings")}</button></>}
  </small>;
}
