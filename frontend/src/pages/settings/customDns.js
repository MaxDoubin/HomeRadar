// Helpers for the friendly "names on your network" editor. The API still stores the
// records as a JSON object string like {"printer.lan": "192.168.1.20"}.

import { t } from "../../lib/i18n";

let nextRowId = 1;
export function newRow(name = "", ip = "") {
  return { id: nextRowId++, name, ip };
}

// Turn the stored JSON string into editable rows. Anything unreadable becomes no rows.
export function parseRecords(json) {
  try {
    const parsed = JSON.parse(json || "{}");
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return [];
    return Object.entries(parsed).map(([name, ip]) => newRow(name, typeof ip === "string" ? ip : ""));
  } catch {
    return [];
  }
}

export function isIpAddress(value) {
  const text = value.trim();
  const v4 = text.match(/^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/);
  if (v4) return v4.slice(1).every((part) => Number(part) <= 255);
  return /^[0-9a-f:]+$/i.test(text) && text.includes(":") && text.split(":").length <= 8 && !/:::/.test(text);
}

const NAME_PATTERN = /^(?=.{1,253}$)[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)*$/i;

// Returns { errors: {rowId: {name?, ip?}}, json } where json is the payload string to save.
export function validateRows(rows) {
  const errors = {};
  const records = {};
  const seen = new Map();
  for (const row of rows) {
    const name = row.name.trim().replace(/\.$/, "");
    const ip = row.ip.trim();
    if (!name && !ip) continue; // an untouched blank row is ignored
    const problems = {};
    if (!name) problems.name = t("Enter a name, like printer.lan.");
    else if (!NAME_PATTERN.test(name)) problems.name = t("Use letters, numbers, dots and dashes only, with no spaces.");
    else if (seen.has(name.toLowerCase())) problems.name = t("This name is already listed above.");
    if (!ip) problems.ip = t("Enter the IP address, like 192.168.1.20.");
    else if (!isIpAddress(ip)) problems.ip = t("That doesn't look like an IP address. Use something like 192.168.1.20.");
    if (name) seen.set(name.toLowerCase(), true);
    if (Object.keys(problems).length) errors[row.id] = problems;
    else records[name] = ip;
  }
  return { errors, json: JSON.stringify(records) };
}
