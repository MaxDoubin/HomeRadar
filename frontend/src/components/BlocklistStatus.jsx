import React from "react";
import { t } from "../lib/i18n";

const KNOWN = ["never_downloaded", "updating", "ready", "failed"];

// Works out an honest blocklist line from the dashboard payload:
//   data.status.dns_enabled       false when web filtering is switched off
//   data.status.blocklist_status  one of KNOWN, refreshed by the live socket
//   data.status.blocklist_domains how many domains are loaded right now
//   data.blocklists               { state, domain_count, stale, last_error, ... } from GET /dashboard
// The live socket only refreshes data.status, so that wins over data.blocklists.
export function blocklistState(data = {}) {
  const status = data.status || {};
  const detail = data.blocklists && typeof data.blocklists === "object" ? data.blocklists : {};
  const count = Number(status.blocklist_domains ?? detail.domain_count) || 0;
  let state = [status.blocklist_status, detail.state].find((value) => KNOWN.includes(value)) || null;
  if (!state) state = count > 0 ? "ready" : "never_downloaded";
  if (state === "ready" && count === 0) state = "never_downloaded";
  // Filtering switched off: the lists may be loaded, but nothing is being blocked.
  if (status.dns_enabled === false) return { state: "off", count, stale: false };
  return { state, count, stale: state === "ready" && detail.stale === true };
}

function Line({ state, children, action, actionLabel, actionHint }) {
  return <small data-blocklist-state={state}>
    {children}
    {action && <> <button type="button" className="link-button" onClick={action} aria-label={`${actionLabel}: ${actionHint}`}>{actionLabel}</button></>}
  </small>;
}

// `loaded` is false until the first dashboard payload arrives; until then we say
// nothing rather than guess (an empty payload would look like "not downloaded").
export function BlocklistStatus({ data, loaded = true, onOpenSettings, onOpenProtection }) {
  if (!loaded) return null;
  const { state, count, stale } = blocklistState(data);
  if (state === "off") {
    return <Line state="off" action={onOpenProtection} actionLabel={t("See Protection")} actionHint={t("Open the Protection page")}>
      {t("Protection is off. Nothing is being blocked.")}
    </Line>;
  }
  if (state === "updating") return <small data-blocklist-state="updating" role="status">{t("Updating blocklists…")}</small>;
  if (state === "ready") {
    const blocking = t("Blocking {count} known bad domains", { count: count.toLocaleString() });
    if (!stale) return <small data-blocklist-state="ready">{blocking}</small>;
    return <Line state="ready" action={onOpenSettings} actionLabel={t("Open Settings")} actionHint={t("Open Settings to manage blocklists")}>
      {blocking}. {t("The list hasn't been refreshed in a while.")}
    </Line>;
  }
  return <Line state={state} action={onOpenSettings} actionLabel={t("Open Settings")} actionHint={t("Open Settings to manage blocklists")}>
    {state === "failed" ? t("Blocklist update failed") : t("Blocklists not downloaded yet")}
  </Line>;
}
