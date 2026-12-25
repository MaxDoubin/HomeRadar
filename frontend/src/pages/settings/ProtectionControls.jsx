import React, { useEffect, useState } from "react";
import { t } from "../../lib/i18n";
import { entryName } from "../../insights";
import { getBypass, getSafeSearch, isMissing, setBypass, setSafeSearch } from "../../lib/dnsApi";
import { Notice } from "../../components/Notice";
import { useToast } from "../../components/Toast";

// Loads once, hides itself when the backend doesn't have the endpoint (404).
function useEndpoint(load) {
  const [data, setData] = useState(null);
  const [missing, setMissing] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    load().then((value) => live && setData(value)).catch((err) => {
      if (!live) return;
      if (isMissing(err)) setMissing(true); else setError(err.message || t("Couldn't load these settings."));
    });
    return () => { live = false; };
  }, []);
  return { data, setData, missing, error };
}

const YOUTUBE = [
  ["off", "Off", "No filter. Videos play as usual."],
  ["moderate", "Moderate", "Hides most videos meant for adults."],
  ["strict", "Strict", "Hides more, including some mature topics. Best for younger kids."],
];

export function SafeSearchSettings() {
  const toast = useToast();
  const { data, setData, missing, error: loadError } = useEndpoint(getSafeSearch);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (missing) return null;
  const change = async (changes, okText) => {
    setBusy(true); setError("");
    try {
      const next = await setSafeSearch(changes);
      setData((current) => ({ ...current, ...next }));
      toast.success(okText);
    } catch (err) {
      const text = err.message || t("Couldn't save that. Try again.");
      setError(text); toast.error(text);
    } finally { setBusy(false); }
  };
  const level = data?.youtube_restricted || "off";
  return <div className="panel protection-controls">
    <header><h3>{t("Safe search")}</h3></header>
    <label className="toggle-row">
      <span><b>{t("Safe search for search engines")}</b><small>{t("Hides adult and explicit results in Google, Bing and DuckDuckGo on every device that uses Home Radar. Other search engines aren't changed. You can change this for one device in its details.")}</small></span>
      <input type="checkbox" checked={Boolean(data?.enabled)} disabled={!data || busy} onChange={(e) => change({ enabled: e.target.checked }, e.target.checked ? t("Safe search is on.") : t("Safe search is off."))} />
    </label>
    <fieldset className="radio-group" disabled={!data || busy}>
      <legend><b>{t("YouTube Restricted Mode")}</b></legend>
      {YOUTUBE.map(([value, label, help]) => <label key={value} className="radio-row">
        <input type="radio" name="youtube-level" value={value} checked={level === value} onChange={() => change({ youtube_restricted: value }, t("YouTube is now set to {level}.", { level: t(label).toLowerCase() }))} />
        <span><b>{t(label)}</b><small>{t(help)}</small></span>
      </label>)}
    </fieldset>
    {(error || loadError) && <Notice tone="warn" text={error || loadError} />}
  </div>;
}

const BYPASS = [
  ["block_canaries", "Stop apps from switching DNS off", "Some browsers and phones check whether a network allows private DNS. Home Radar tells them it doesn't, so they keep using Home Radar. Rarely, an app may show a warning that private DNS is unavailable."],
  ["block_public_doh", "Block outside private DNS services", "Stops apps from sending their lookups to public encrypted-DNS services, like Cloudflare or Google, that would skip Home Radar's protection. Some privacy apps and VPNs that use those services may stop working on your network."],
  ["detect_encrypted_dns", "Tell me when a device tries to skip Home Radar", "Notes which devices contact those services, so you can see who is trying. Turning this on blocks nothing by itself."],
];

export function BypassSettings() {
  const toast = useToast();
  const { data, setData, missing, error: loadError } = useEndpoint(getBypass);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  if (missing) return null;
  const toggle = async (key, value, label) => {
    setBusy(key); setError("");
    try {
      const next = await setBypass({ [key]: value });
      setData(next);
      toast.success(value ? t("{label} is on.", { label: t(label) }) : t("{label} is off.", { label: t(label) }));
    } catch (err) {
      const text = err.message || t("Couldn't save that. Try again.");
      setError(text); toast.error(text);
    } finally { setBusy(""); }
  };
  const detected = data?.devices_detected || [];
  return <div className="panel protection-controls">
    <header><h3>{t("Stop apps from skipping Home Radar")}</h3></header>
    <p className="subtle">{t("Some apps and phones can send their website lookups through a private route that Home Radar can't see or filter. These switches close the most common ones.")}</p>
    {BYPASS.map(([key, label, help]) => <label key={key} className="toggle-row">
      <span><b>{t(label)}</b><small>{t(help)}</small></span>
      <input type="checkbox" checked={Boolean(data?.[key])} disabled={!data || busy === key} onChange={(e) => toggle(key, e.target.checked, label)} />
    </label>)}
    {detected.length > 0 && <div className="notice warn" role="status"><p>{t("In the last 7 days these devices tried to use outside private DNS:")}</p>
      <ul className="plain-list">{detected.map((item) => <li key={item.device_id}>{entryName(item)}</li>)}</ul></div>}
    {(error || loadError) && <Notice tone="warn" text={error || loadError} />}
  </div>;
}
