import React from "react";
import { api } from "../../api";
import { plural } from "../../insights";
import { Notice } from "../../components/Notice";

// `health`, `backups` and `refreshSystem` come from Settings, which loads them on open.
export function ThisComputerSection({ health, backups, refreshSystem }) {
  const healthy = health?.status === "healthy";
  return <div className="settings-group">
    <h2>This computer</h2>
    <div className="panel">
      <div className="setting-row">
        <div><b className={health ? (healthy ? "good-text" : "warn-text") : ""}>{health ? (healthy ? "Running normally" : "Needs attention") : "Checking…"}</b><p className="subtle">Database {health?.database || "…"} · {health ? `${health.disk.free_percent}% disk free` : "…"} · {plural(backups.length, "backup")} · DNS filtering {health?.dns?.enabled ? "on" : "off"}</p></div>
        <div className="button-pair"><button onClick={async () => { await api("/backups", { method: "POST" }); refreshSystem(); }}>Create backup</button>{backups[0] && <a className="button" href={`/backups/${backups[0].name}`}>Download latest</a>}</div>
      </div>
      {(health?.warnings || []).map((warning) => <Notice key={warning} tone="warn" text={warning} />)}
    </div>
  </div>;
}
