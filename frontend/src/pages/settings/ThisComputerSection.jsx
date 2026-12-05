import React, { useState } from "react";
import { api, getStoredToken } from "../../api";
import { plural } from "../../insights";
import { Notice } from "../../components/Notice";
import { InfoTip } from "../../components/InfoTip";
import { SettingsGroup } from "./SettingsGroup";

const API_ROOT = import.meta.env.VITE_API_ROOT || "";

// Download a backup with the access token (a plain link can't send it) and save it as a file.
async function downloadBackupFile(name) {
  const headers = {};
  const token = getStoredToken();
  if (token) headers["X-HomeRadar-Token"] = token;
  const response = await fetch(`${API_ROOT}/backups/${encodeURIComponent(name)}`, { headers, cache: "no-store" });
  if (!response.ok) throw new Error(response.status === 404 ? "That backup no longer exists." : `The download failed (error ${response.status}).`);
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// `health`, `backups` and `refreshSystem` come from Settings, which loads them on open.
export function ThisComputerSection({ health, backups, refreshSystem }) {
  const healthy = health?.status === "healthy";
  const [busy, setBusy] = useState(""); // "create" | "download" | ""
  const [notice, setNotice] = useState(null);
  const createBackup = async () => {
    setBusy("create");
    setNotice(null);
    try {
      const result = await api("/backups", { method: "POST" });
      await refreshSystem?.();
      setNotice({ tone: "good", text: `Backup saved${result?.backup?.name ? `: ${result.backup.name}` : ""}. You can download it now.` });
    } catch (err) {
      setNotice({ tone: "warn", text: "Couldn't make a backup. Nothing was changed. Try again.", detail: err.message });
    } finally {
      setBusy("");
    }
  };
  const downloadLatest = async () => {
    const name = backups[0]?.name;
    if (!name) return;
    setBusy("download");
    setNotice(null);
    try {
      await downloadBackupFile(name);
      setNotice({ tone: "good", text: `Downloaded ${name}. Keep it somewhere safe, like a USB drive.` });
    } catch (err) {
      setNotice({ tone: "warn", text: "Couldn't download the backup. Try again.", detail: err.message });
    } finally {
      setBusy("");
    }
  };
  return <SettingsGroup id="computer" title="This computer" intro="How the computer running Home Radar is doing, and a saved copy of its information.">
    <div className="panel">
      <div className="setting-row">
        <div><b className={health ? (healthy ? "good-text" : "warn-text") : ""}>{health ? (healthy ? "Running normally" : "Needs attention") : "Checking…"}</b><p className="subtle">Database {health?.database || "…"} · {health ? `${health.disk.free_percent}% disk free` : "…"} · {plural(backups.length, "backup")} · <abbr title="Domain Name System">DNS</abbr> filtering {health?.dns?.enabled ? "on" : "off"}</p></div>
      </div>
      {(health?.warnings || []).map((warning) => <Notice key={warning} tone="warn" text={warning} />)}
      <div className="setting-row">
        <div><b>Backups <InfoTip term="backup" /></b><p className="subtle">Save a copy of Home Radar's information, then download it to keep somewhere safe.</p></div>
        <div className="button-pair"><button onClick={createBackup} disabled={!!busy}>{busy === "create" ? "Creating backup…" : "Create backup"}</button>{backups[0] && <button onClick={downloadLatest} disabled={!!busy}>{busy === "download" ? "Downloading…" : "Download latest"}</button>}</div>
      </div>
      {notice && <Notice {...notice} />}
    </div>
  </SettingsGroup>;
}
