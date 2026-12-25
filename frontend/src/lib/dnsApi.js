// Thin wrappers around the DNS protection endpoints (allow list, SafeSearch, bypass).
// Every caller treats a 404 as "this Home Radar is too old for the feature": use
// isMissing(err) to hide the control instead of showing an error.
import { api } from "../api";
import { deviceName } from "../insights";
import { categoryInline } from "./categories";
import { clockTime } from "./clock";
import { t } from "./i18n";

export const isMissing = (err) => err?.status === 404;
const json = (method, body) => ({ method, body: JSON.stringify(body) });

// `at` ("22:00") asks how the same check would go at another time of today. trace=1 also
// lists the steps the decision went through; an older Home Radar ignores both.
export const checkDomain = (domain, deviceId, at = "") =>
  api(`/dns/check?domain=${encodeURIComponent(domain)}${deviceId != null ? `&device_id=${encodeURIComponent(deviceId)}` : ""}&trace=1${at ? `&at=${encodeURIComponent(at)}` : ""}`);

// The built-in help list (crisis lines, Wi-Fi calling). There is no way to change it.
export const getAlwaysReachable = () => api("/dns/always-reachable");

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
  bypass: "Apps can use it to skip Home Radar, and you chose to stop that.",
};

// Whose choice blocks this kind of website: the home's, a person's or this device's.
const BLOCK_CHOICES = {
  home: "It's on the {category} list, which is blocked for everyone at home.",
  person: "It's on the {category} list, which is blocked for {name}.",
  device: "It's on the {category} list, which is blocked for this device only.",
};

// `result` is the answer of /dns/check. "" when its own `explanation` says it all.
export function blockReason(result) {
  const until = clockTime(result.bedtime_until);
  if (until) return t("It's bedtime on this device (until {time}).", { time: until });
  if (result.explanation && (result.category === "policy" || result.category === "quarantine")) return "";
  const choice = BLOCK_CHOICES[result.decided_by?.scope];
  if (choice) return t(choice, { category: categoryInline(result.category), name: result.decided_by.person_name });
  if (result.category === "policy") {
    return result.reason === "custom device domain rule" // backend/dns/decision.py
      ? t("It's on the blocked websites list of this device.")
      : t("It's blocked by a household rule, like bedtime or a personal block.");
  }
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
