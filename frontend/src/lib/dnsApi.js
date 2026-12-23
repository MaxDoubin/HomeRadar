// Thin wrappers around the DNS protection endpoints (allow list, SafeSearch, bypass).
// Every caller treats a 404 as "this Home Radar is too old for the feature": use
// isMissing(err) to hide the control instead of showing an error.
import { api } from "../api";
import { clockLabel } from "../components/clock";
import { deviceName } from "../insights";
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

// Why a website is blocked, one whole sentence per kind so every language can say it well.
const BLOCK_REASONS = {
  threat: "It's on a list of known malware, phishing or scam sites, so Home Radar stops devices from reaching it to keep your family safe.",
  ads_trackers: "It's on a list of ads and trackers, so Home Radar blocks it.",
  adult: "It's on the list of adult websites, which you chose to block.",
  gambling: "It's on the list of gambling websites, which you chose to block.",
  social: "It's on the list of social media websites, which you chose to block.",
  gaming: "It's on the list of gaming websites, which you chose to block.",
  streaming: "It's on the list of streaming websites, which you chose to block.",
  policy: "It's on the blocked websites list of this device.",
  bypass: "Apps can use it to skip Home Radar, and you chose to stop that.",
};

// `result` is the answer of /dns/check. "" when its own `explanation` says it all.
export function blockReason(result) {
  if (result.bedtime_until) return t("It's bedtime on this device until {time}.", { time: clockLabel(result.bedtime_until) });
  if (result.explanation && (result.category === "policy" || result.category === "quarantine")) return "";
  return t(BLOCK_REASONS[result.category] || "It's on one of Home Radar's block lists.");
}

// What to say after somebody blocked a device. `reply` is the answer of the server: a block
// only does something while protection runs, so it never claims more than that.
export const blockedText = (reply, done) => (reply?.protection_on === false
  ? t("Marked as blocked. This takes effect once protection is on.") : done);

export const DURATIONS = [
  { value: "", label: "For good" },
  { value: "60", label: "For 1 hour" },
  { value: "1440", label: "For 1 day" },
  { value: "10080", label: "For 1 week" },
];

// The name the person chose, or one the app derives, in the language of the page.
export const deviceLabel = (device) => (!device?.display_name && device?.name) || deviceName(device);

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
