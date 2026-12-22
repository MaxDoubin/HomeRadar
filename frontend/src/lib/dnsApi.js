// Thin wrappers around the DNS protection endpoints (allow list, SafeSearch, bypass).
// Every caller treats a 404 as "this Home Radar is too old for the feature": use
// isMissing(err) to hide the control instead of showing an error.
import { api } from "../api";
import { t } from "./i18n";

export const isMissing = (err) => err?.status === 404;
const json = (method, body) => ({ method, body: JSON.stringify(body) });

export const checkDomain = (domain, deviceId) =>
  api(`/dns/check?domain=${encodeURIComponent(domain)}${deviceId != null ? `&device_id=${encodeURIComponent(deviceId)}` : ""}`);

export const allowDomain = ({ domain, scope = "household", deviceId = null, minutes = null, confirmThreat = false }) =>
  api("/dns/allow", json("POST", {
    domain,
    scope,
    device_id: scope === "device" ? deviceId : null,
    minutes: minutes || null,
    confirm_threat: Boolean(confirmThreat),
  }));

export const listAllowed = () => api("/dns/allow");

export const removeAllowed = ({ domain, scope = "household", deviceId = null }) =>
  api(`/dns/allow/${encodeURIComponent(domain)}?scope=${scope}${scope === "device" && deviceId != null ? `&device_id=${encodeURIComponent(deviceId)}` : ""}`, { method: "DELETE" });

export const getSafeSearch = () => api("/dns/safesearch");
export const setSafeSearch = (changes) => api("/dns/safesearch", json("PUT", changes));
export const setDeviceSafeSearch = (deviceId, changes) => api(`/devices/${deviceId}/dns/safesearch`, json("PUT", changes));
export const resetDeviceSafeSearch = (deviceId) => api(`/devices/${deviceId}/dns/safesearch`, { method: "DELETE" });

export const getBypass = () => api("/dns/bypass");
export const setBypass = (changes) => api("/dns/bypass", json("PUT", changes));

// Plain-English wording for the "why" fields returned by /dns/check.
const CATEGORY_WORDS = {
  threat: "a list of known malware, phishing or scam sites",
  ads_trackers: "an ad and tracker list",
  adult: "the adult websites category",
  gambling: "the gambling category",
  social: "the social media category",
  gaming: "the gaming category",
  streaming: "the streaming category",
  policy: "a household rule (such as bedtime or a custom block)",
  quarantine: "a device that is waiting for your approval",
  bypass: "protection against apps skipping Home Radar",
};
export const categoryWords = (category) => CATEGORY_WORDS[category] || "one of Home Radar's block lists";

export const DURATIONS = [
  { value: "", label: "For good" },
  { value: "60", label: "For 1 hour" },
  { value: "1440", label: "For 1 day" },
  { value: "10080", label: "For 1 week" },
];

export function deviceLabel(device) {
  // "Unknown device" is the appliance's stand-in for a missing name, so it isn't a name to keep.
  const name = device?.display_name === "Unknown device" ? t("Unknown device") : device?.display_name;
  return name || device?.name || device?.hostname || device?.ip || t("Device {id}", { id: device?.id });
}

// Light client-side check; the server does the real validation.
export function looksLikeDomain(value) {
  const text = String(value || "").trim().toLowerCase().replace(/^https?:\/\//, "").split("/")[0];
  return /^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$/.test(text);
}

export function formatRemaining(seconds) {
  if (seconds == null) return null;
  if (seconds < 3600) return { unit: "minutes", n: Math.max(1, Math.round(seconds / 60)) };
  if (seconds < 86400) return { unit: "hours", n: Math.round(seconds / 3600) };
  return { unit: "days", n: Math.round(seconds / 86400) };
}
