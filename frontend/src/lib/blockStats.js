// The numbers Home and the report card show, worked out in one place so every tile agrees.
//
// "Today" counts come from the dashboard's traffic summary. The backend splits blocked
// lookups by the reason recorded for each one (threats_blocked / trackers_blocked /
// other_blocked). `traffic.blocked` counts every refused lookup, ads and trackers
// included, so it is never called "threats": without the split (an older appliance)
// the single number is labelled "blocked lookups".
const count = (value) => (Number.isFinite(Number(value)) && Number(value) > 0 ? Number(value) : 0);

export function blockStats(traffic = {}) {
  const has = (key) => traffic[key] !== undefined && traffic[key] !== null;
  const split = has("threats_blocked") || has("trackers_blocked");
  return {
    split,
    total: count(traffic.blocked),
    threats: count(traffic.threats_blocked),
    trackers: count(traffic.trackers_blocked),
    other: count(traffic.other_blocked),
  };
}

// How many devices Home may honestly call "protected". A device is only protected when
// its website lookups really go through Home Radar, which GET /protection/status reports.
// `known` is false until that answer arrives, so nothing is claimed in the meantime; the
// dashboard's own dns_enabled flag still lets us say "off" if the status call failed.
export function coverage(protection, status = {}, deviceCount = 0) {
  if (!protection || typeof protection !== "object" || typeof protection.level !== "string") {
    if (status.dns_enabled === false) return { known: true, level: "off", covered: 0, total: count(deviceCount) };
    return { known: false, level: null, covered: 0, total: count(deviceCount) };
  }
  const total = count(protection.total_devices ?? deviceCount);
  const off = protection.level === "off" || protection.dns_filtering_enabled === false;
  const covered = off ? 0 : Math.min(count(protection.protected_devices), total);
  // After an address change nobody is safe yet, even if every device asked recently.
  const moved = protection.address?.state === "moved";
  const level = off ? "off" : covered === 0 ? "unprotected" : covered < total || moved ? "partial" : "protected";
  return { known: true, level, covered, total };
}
