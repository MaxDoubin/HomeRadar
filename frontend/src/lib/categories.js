// "What to block": the kinds of websites Home Radar can block, in plain words, and the
// calls that read and save the choice for the home, a person or one device.
import { api } from "../api";
import { getLanguage, t } from "./i18n";

// `label` names a row, `inline` is the same thing inside a sentence ("Blocks social media").
export const CATEGORIES = {
  threat: { label: "Malware & phishing", inline: "malware and phishing", about: "Websites known to spread viruses or steal passwords." },
  ads_trackers: { label: "Ads & trackers", inline: "ads and trackers", about: "Advertising, and companies that follow what you do online." },
  adult: { label: "Adult content", inline: "adult content", about: "Pornography and other adults-only websites." },
  gambling: { label: "Gambling", inline: "gambling", about: "Online casinos, betting and poker." },
  social: { label: "Social media", inline: "social media", about: "Facebook, Instagram, TikTok, Snapchat, X, Reddit, Discord and similar." },
  gaming: { label: "Gaming", inline: "gaming", about: "Game stores and online games such as Steam, Roblox and Xbox." },
  streaming: { label: "Streaming", inline: "streaming", about: "Video and music such as Netflix, YouTube and Spotify." },
};

export const PRESETS = {
  young_child: { label: "Young child" },
  teen: { label: "Teen" },
  adult: { label: "Adult" },
};

// Blocking one of these can break apps that share the same servers.
const BROAD = ["social", "gaming", "streaming"];
export const isBroad = (id) => BROAD.includes(id);

export const categoryLabel = (id, fallback = id) => t(CATEGORIES[id]?.label || fallback);
export const categoryAbout = (id, fallback = "") => t(CATEGORIES[id]?.about || fallback);
export const categoryInline = (id) => (CATEGORIES[id] ? t(CATEGORIES[id].inline) : id);

// "ads and trackers, gambling, and social media", joined the way each language does it.
export function categoryList(ids) {
  const words = ids.map(categoryInline);
  try {
    return new Intl.ListFormat(getLanguage(), { style: "long", type: "conjunction" }).format(words);
  } catch {
    return words.join(", "); // browsers without Intl.ListFormat
  }
}

const json = (method, body) => ({ method, body: JSON.stringify(body) });

export const getHomeCategories = () => api("/dns/categories");
export const setHomeCategory = (id, enabled) => api(`/dns/categories/${id}`, json("POST", { enabled }));

export const getDeviceCategories = (deviceId) => api(`/devices/${deviceId}/dns/categories`);
export const setDeviceCategory = (deviceId, id, mode) => api(`/devices/${deviceId}/dns/categories/${id}`, json("PUT", { mode }));

export const getPersonCategories = (personId) => api(`/people/${personId}/categories`);
export const setPersonCategories = (personId, choices) => api(`/people/${personId}/categories`, json("PUT", { choices }));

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
