// "What to block": the kinds of websites Home Radar can block, in plain words, and the
// calls that read and save the choice for the home, a person or one device.
import { api } from "../api";
import { entryName } from "../insights";
import { translateBackend } from "./backendText";
import { friendlyError, rawMessage } from "./format";
import { getLanguage, t } from "./i18n";

// `label` names a row, `inline` is the same thing inside a sentence ("Blocks social media"),
// and `block` names the home switch by what turning it on does.
export const CATEGORIES = {
  threat: { label: "Malware & phishing", inline: "malware and phishing", about: "Websites known to spread viruses or steal passwords." },
  ads_trackers: { label: "Ads & trackers", inline: "ads and trackers", block: "Block ads and trackers", about: "Advertising, and companies that follow what you do online." },
  adult: { label: "Adult content", inline: "adult content", block: "Block adult content", about: "Pornography and other adults-only websites." },
  gambling: { label: "Gambling", inline: "gambling", block: "Block gambling", about: "Online casinos, betting and poker." },
  social: { label: "Social media", inline: "social media", block: "Block social media", about: "Facebook, Instagram, TikTok, Snapchat, X, Reddit, Discord and similar." },
  gaming: { label: "Gaming", inline: "gaming", block: "Block gaming", about: "Well-known game stores and online games, such as Steam, Roblox and Xbox. Smaller ones may still open." },
  streaming: { label: "Streaming", inline: "streaming", block: "Block streaming", about: "Well-known video and music services, such as Netflix, YouTube and Spotify. Smaller ones may still open." },
};

// The same words as the profile's own "Kid / Teen / Adult", so a parent finds the match.
export const PRESETS = {
  young_child: { label: "Kid", role: "kid" },
  teen: { label: "Teen", role: "teen" },
  adult: { label: "Adult", role: "adult" },
};

// Blocking one of these can break apps that share the same servers.
const BROAD = ["social", "gaming", "streaming"];
export const isBroad = (id) => BROAD.includes(id);

export const categoryLabel = (id, fallback = id) => t(CATEGORIES[id]?.label || fallback);
export const categoryAbout = (id, fallback = "") => t(CATEGORIES[id]?.about || fallback);
export const categoryBlock = (id, fallback = id) => t(CATEGORIES[id]?.block || fallback);
export const categoryInline = (id) => (CATEGORIES[id] ? t(CATEGORIES[id].inline) : id);

// "ads and trackers, gambling, and social media", joined the way each language does it.
export const categoryList = (ids) => wordList(ids.map(categoryInline));
export function wordList(words) {
  try {
    return new Intl.ListFormat(getLanguage(), { style: "long", type: "conjunction" }).format(words);
  } catch {
    return words.join(", "); // browsers without Intl.ListFormat
  }
}

// The device a choice or a difference is about; "" when the reply doesn't name it.
export const choiceDevice = ({ device, device_id, device_name }) => (device_name ? entryName({ ...device, device_id, name: device_name }) : "");

// Is this kind of website blocked here? `follow` is what applies without an own choice.
export const isBlocked = (row, follow = row.household_enabled) => row.always_on || (row.mode === "inherit" ? follow : row.mode === "on");

// The reason a request failed, for the end of a sentence. The appliance writes its reasons in
// English, so one without a translation is left out ("") instead of mixing two languages.
// `fallback` is what to say when the failure itself says nothing.
export function reasonFor(err, fallback) {
  const reason = translateBackend(friendlyError(err, fallback));
  return getLanguage() !== "en" && reason === rawMessage(err) ? "" : reason;
}
export function saveError(err) {
  const reason = reasonFor(err);
  return reason
    ? t("Couldn't save that, so nothing changed. {reason}", { reason })
    : t("Couldn't save that, so nothing changed. Try again in a moment.");
}

const json = (method, body) => ({ method, body: JSON.stringify(body) });

export const getHomeCategories = () => api("/dns/categories");
export const setHomeCategory = (id, enabled) => api(`/dns/categories/${id}`, json("POST", { enabled }));

export const getDeviceCategories = (deviceId) => api(`/devices/${deviceId}/dns/categories`);
export const setDeviceCategory = (deviceId, id, mode) => api(`/devices/${deviceId}/dns/categories/${id}`, json("PUT", { mode }));

export const getPersonCategories = (personId) => api(`/people/${personId}/categories`);
// `change` is { choices } or the `undo` of an earlier reply, which also holds single devices' choices.
export const setPersonCategories = (personId, change) => api(`/people/${personId}/categories`, json("PUT", change));

// Downloads the lists in use. Ads & trackers has its own list and its own call, needed only
// when that list isn't here yet. Resolves to "ok", "partly" or "failed".
export async function updateLists(categories) {
  const calls = [api("/dns/categories/update", { method: "POST" })];
  if (categories.some((row) => row.id === "ads_trackers" && ["not_downloaded", "starter"].includes(row.list_state))) {
    calls.push(api("/blocklists/update", { method: "POST" }));
  }
  const settled = await Promise.allSettled(calls);
  const refused = settled.find((item) => item.status === "rejected");
  if (refused && settled.every((item) => item.status === "rejected")) throw refused.reason;
  const sources = settled.flatMap((item) => (item.status === "fulfilled" ? item.value?.sources || [] : [{ ok: false }]));
  if (sources.every((source) => source.ok)) return "ok";
  return sources.some((source) => source.ok) ? "partly" : "failed";
}
