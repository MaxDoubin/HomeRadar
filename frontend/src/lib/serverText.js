// Translates the sentences the appliance writes itself (timeline entries, alert
// titles, internet health headlines, the outside-connections list...).
//
// The backend writes those in English. Fixed sentences are ordinary dictionary keys,
// so t() already handles them. Sentences with a name or number inside are matched
// against the TEMPLATES below, which are dictionary keys too ("{who} was approved").
// Anything unrecognised is shown as the backend wrote it, so a new backend sentence
// degrades to English rather than breaking.
import { getLanguage, t } from "./i18n";

// Most specific first: the first template that matches wins.
export const TEMPLATES = [
  // What happened (backend/timeline.py)
  "{who} joined your network",
  "{who} was approved",
  "{who} was blocked",
  "{who} is waiting for approval",
  "Forgot {name}",
  "\"{title}\" was resolved.",
  "New alert: {title}",
  // What to block (backend/api/category_routes.py)
  "{category} is now blocked for {who}",
  "{category} is now allowed for {who}",
  "{category} for {who} is back to the usual setting",
  "What to block was changed for {who}",
  "{who}'s safety score improved to {score}",
  "{who}'s safety score dropped to {score}",
  "It improved from {from} to {to}. Reason: {reason}.",
  "It dropped from {from} to {to}. Reason: {reason}.",
  "It improved from {from} to {to}.",
  "It dropped from {from} to {to}.",
  "Stopped 1 dangerous connection from {who}",
  "Stopped {count} dangerous connections from {who}",
  "Stopped 1 dangerous connection",
  "Stopped {count} dangerous connections",
  "{who} tried to reach a known-bad website 1 time this hour. Example: {domain}. It was blocked before it could cause harm.",
  "{who} tried to reach a known-bad website {count} times this hour. Example: {domain}. It was blocked before it could cause harm.",
  "{who} tried to reach a known-bad website 1 time this hour. It was blocked before it could cause harm.",
  "{who} tried to reach a known-bad website {count} times this hour. It was blocked before it could cause harm.",
  "Home Radar's address was confirmed as {address}",
  // Alert titles
  "Suspicious connection: {address}",
  "Blocked a dangerous website: {domain}",
  "Unusual activity from {who}",
  "Home Radar found 1 device on your network",
  "Home Radar found {count} devices on your network",
  "Your internet was slow for {length} starting at {when}",
  "Your internet was slow for {length} at {when}",
  "Your internet was down for {length} at {when}",
  // Internet health (backend/monitor/internet_health.py)
  "Your internet has been down for {length} at {when}",
  // Router checkup (backend/monitor/router_checkup.py)
  "Needs attention soon: Found {count} thing(s) to look at on your router, including {opened} port(s) open to the internet.",
  "Needs attention soon: Found {count} thing(s) to look at on your router.",
  "Found {count} thing(s) to look at on your router, including {opened} port(s) open to the internet.",
  "Found {count} thing(s) to look at on your router.",
  "Port {port} is open to the internet for {who}",
  "Your router forwards {protocol} port {port} from the internet to {who} (port {internal}). Anyone on the internet can try to reach that device.",
  "1. Open your router's admin page in a browser (often the address printed on the router's label).\n2. Sign in with your admin account.\n3. Look for 'Port Forwarding', 'Virtual Server' or 'UPnP' menus.\n4. Delete the entry for port {port} if you do not recognise it.\n5. Turn UPnP off so it does not come back, then restart the device.",
  "http://{address}/ answered; https://{other}/ did not",
  "page title: {text}",
  "{address} advertises an Internet Gateway Device",
  // Known vulnerabilities of one device (backend/insights/vulnerabilities.py)
  "{maker} makes network chips used inside many brands' products, so it doesn't identify this device's brand. Home Radar doesn't match it against the catalog.",
  "The demo sample of CISA's catalog doesn't cover {maker}. Download the full catalog from Settings for a real check.",
  "CISA lists no recent actively exploited router issues from {maker}.",
  "CISA lists no recent actively exploited camera issues from {maker}.",
  "CISA lists no recent actively exploited NAS issues from {maker}.",
  "CISA lists no recent actively exploited TV or streaming-device issues from {maker}.",
  "CISA lists no recent actively exploited printer issues from {maker}.",
  // Outside connections (backend/privacy.py)
  "Home Radar can make {total} kinds of outside connection; {enabled} are switched on right now.",
  "Ad and tracker blocklist ({host})",
  "Upstream DNS server ({host})",
];

const NUMERIC = new Set(["count", "score", "from", "to", "port", "internal", "opened", "total", "enabled"]);
const escape = (text) => String(text).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

function compile(template) {
  const names = [];
  const source = template.split(/\{(\w+)\}/).map((part, index) => {
    if (index % 2 === 0) return escape(part);
    names.push(part);
    return NUMERIC.has(part) ? "([\\d,.]+?)" : "([\\s\\S]+?)";
  }).join("");
  return { template, names, pattern: new RegExp(`^${source}$`) };
}
const COMPILED = TEMPLATES.map(compile);

// "1 hour 5 minutes" as the backend's format_duration() writes it.
function translateLength(text) {
  if (text === "less than a minute") return t(text);
  return text.replace(/\b(hours?|minutes?)\b/g, (word) => t(word));
}

function translateValue(name, value) {
  // Only words the appliance wrote itself; never touch a person's or device's own name.
  if (name === "who") return ["A device", "one device", "everyone at home"].includes(value) ? t(value) : value;
  if (name === "category") return t(value);
  if (name === "title") return serverText(value);
  if (name === "length") return translateLength(value);
  return value;
}

export function serverText(text) {
  if (!text || typeof text !== "string" || getLanguage() === "en") return text;
  const exact = t(text);
  if (exact !== text) return exact;
  for (const { template, names, pattern } of COMPILED) {
    const match = pattern.exec(text);
    if (!match) continue;
    const translated = t(template);
    if (translated === template) return text; // no translation for this language yet
    const vars = {};
    names.forEach((name, index) => { vars[name] = translateValue(name, match[index + 1]); });
    return translated.replace(/\{(\w+)\}/g, (whole, key) => (key in vars ? vars[key] : whole));
  }
  return text;
}

// Translating sentences that the appliance writes.
//
// Some text arrives from the server already written out in English (setup steps, the
// protection headline, self-test results), sometimes with a value baked in:
// "Enter 192.168.1.50 as the Preferred DNS and save." The dictionaries key on the English
// text, so tServer() swaps each known value back to a {placeholder} to find the entry
// ("Enter {address} as the Preferred DNS and save.") and then fills it in again.
// A sentence with no dictionary entry is returned exactly as the server sent it.
// `translate` is t() unless the text has to appear in another language than the dashboard.
export function tServer(text, vars, translate = t) {
  if (typeof text !== "string" || !text) return text;
  if (!vars) return translate(text);
  let key = text;
  const used = {};
  for (const [name, value] of Object.entries(vars)) {
    if (value === null || value === undefined || value === "") continue;
    // Whole values only: 1 must not match inside 12, nor 192.168.1.5 inside 192.168.1.50.
    const pattern = new RegExp(`(?<![\\w.])${escape(value)}(?![\\w]|\\.\\w)`, "g");
    const next = key.replace(pattern, `{${name}}`);
    // A value can itself be a phrase the server wrote ("this appliance's IP address").
    if (next !== key) used[name] = typeof value === "string" ? translate(value) : value;
    key = next;
  }
  // With no entry for the sentence, t() hands the key back and refills the placeholders.
  return translate(key, used);
}
