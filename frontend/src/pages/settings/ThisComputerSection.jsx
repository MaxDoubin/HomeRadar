import React, { useState } from "react";
import { api, getStoredToken } from "../../api";
import { t } from "../../lib/i18n";
import { translateBackend } from "../../lib/backendText";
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
  if (!response.ok) throw new Error(response.status === 404 ? t("That backup no longer exists.") : t("The download failed (error {status}).", { status: response.status }));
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
      setNotice({ tone: "good", text: result?.backup?.name ? t("Backup saved: {name}. You can download it now.", { name: result.backup.name }) : t("Backup saved. You can download it now.") });
    } catch (err) {
      setNotice({ tone: "warn", text: t("Couldn't make a backup. Nothing was changed. Try again."), detail: err.message });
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
      setNotice({ tone: "good", text: t("Downloaded {name}. Keep it somewhere safe, like a USB drive.", { name }) });
    } catch (err) {
      setNotice({ tone: "warn", text: t("Couldn't download the backup. Try again."), detail: err.message });
    } finally {
      setBusy("");
    }
  };
  return <SettingsGroup id="computer" title={t("This computer")} intro={t("How the computer running Home Radar is doing, and a saved copy of its information.")}>
    <div className="panel">
      <div className="setting-row">
        <div><b className={health ? (healthy ? "good-text" : "warn-text") : ""}>{health ? (healthy ? t("Running normally") : t("Needs attention")) : t("Checking…")}</b><p className="subtle">{t("Database {status} · {disk} · {backups} · DNS filtering {state}", { status: health?.database === "ok" ? t("ok") : (health?.database || "…"), disk: health ? t("{percent}% disk free", { percent: health.disk.free_percent }) : "…", backups: backups.length === 1 ? t("{count} backup", { count: 1 }) : t("{count} backups", { count: backups.length }), state: health?.dns?.enabled ? t("on") : t("off") })}</p></div>
      </div>
      {(health?.warnings || []).map((warning) => <Notice key={warning} tone="warn" text={translateBackend(warning)} />)}
      <div className="setting-row">
        <div><b>{t("Backups")} <InfoTip term="backup" /></b><p className="subtle">{t("Save a copy of Home Radar's information, then download it to keep somewhere safe.")} {t("Your email password is left out, for safety.")}</p></div>
        <div className="button-pair"><button onClick={createBackup} disabled={!!busy}>{busy === "create" ? t("Creating backup…") : t("Create backup")}</button>{backups[0] && <button onClick={downloadLatest} disabled={!!busy}>{busy === "download" ? t("Downloading…") : t("Download latest")}</button>}</div>
      </div>
      {notice && <Notice {...notice} />}
    </div>
  </SettingsGroup>;
}
