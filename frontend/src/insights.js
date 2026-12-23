import { translateBackend } from "./lib/backendText";
import { getLanguage, t } from "./lib/i18n";
import { isAddressAlert } from "./lib/status";

const WIFI_DISCONNECTS = /deauth|wi-fi disconnect/i;
const GRADE_CUTOFFS = [
  [97, "A+"], [93, "A"], [90, "A-"],
  [87, "B+"], [83, "B"], [80, "B-"],
  [77, "C+"], [73, "C"], [70, "C-"],
  [67, "D+"], [63, "D"], [60, "D-"],
];

export function letterGrade(score) {
  const value = Number.isFinite(score) ? score : 100;
  for (const [cutoff, grade] of GRADE_CUTOFFS) {
    if (value >= cutoff) return grade;
  }
  return "F";
}

export function gradeVerdict(grade) {
  switch (grade[0]) {
    case "A": return t("Your home network is in great shape.");
    case "B": return t("Solid, with a few things worth reviewing.");
    case "C": return t("Needs attention: a few risks to fix.");
    default: return t("Action needed. Start with the alerts.");
  }
}

// Not in the list below: that one goes by title, and this advice names an address to type
// into the router, so nothing a device says about itself may lead to it.
const ADDRESS_GUIDE = {
  kind: "address",
  meaning: "This computer's address changed. If your router sends devices to Home Radar, it needs the new address, and until then websites may not open at home.",
  action: "Open your router's settings and change the DNS server to the new address. The Protection page shows both addresses and every step.",
};

const ALERT_GUIDES = [
  {
    kind: "new_device",
    match: /new device/i,
    meaning: "A device your family hasn't approved just joined your network. It could be a guest's phone or a new gadget, or someone who shouldn't be there.",
    action: "Recognize it? Mark it as yours. If not, block it: websites and most apps stop working on it while it uses Home Radar. To take it off your Wi-Fi completely, change your Wi-Fi password.",
  },
  {
    kind: "dns_tried",
    match: /^This device tried to use its own encrypted DNS$/,
    meaning: "This device looked for its own encrypted DNS, which would skip Home Radar's protection. Browsers and phones often do this on their own. Home Radar did not let it through.",
    action: "You don't need to do anything.",
  },
  {
    kind: "dns_using",
    match: /^This device may be using its own encrypted DNS$/,
    meaning: "This device may be using its own encrypted DNS, so Home Radar's protection may not work on it. Browsers and phones often do this on their own.",
    action: "On the device, open the settings of the browser or the network and turn off “Secure DNS”, “Private DNS” or “DNS over HTTPS”. Or stop it for the whole home: in Home Radar's Settings, turn on “Block outside private DNS services”.",
  },
  {
    kind: "deauth",
    match: WIFI_DISCONNECTS,
    meaning: "Something is telling devices to leave your Wi-Fi. It can be ordinary, like a router restarting, but a steady stream can also be someone trying to push devices onto a fake network.",
    action: "Use WPA3 (or WPA2) with a strong Wi-Fi password, and turn on \"Protected Management Frames\" in your router settings if it has them. That setting protects the devices that support it.",
  },
  {
    kind: "malicious",
    match: /suspicious connection|malicious|threat/i,
    meaning: "One of your devices contacted an internet address that's on a known threat list. That can mean malware, a hacked smart gadget, or a dangerous ad.",
    action: "Block the device if you don't recognize this activity, then update it and run a malware scan.",
  },
  {
    kind: "blocked",
    match: /blocked dns request|blocked a dangerous website/i,
    meaning: "A device tried to open a website on a list of known malware, phishing or scam sites. Home Radar refused to look it up, so nothing was loaded.",
    action: "You don't need to do anything right now. If it keeps happening, check that device for apps or browser extensions you don't recognize.",
  },
  {
    kind: "anomaly",
    match: /anomaly|unusual/i,
    meaning: "This device is acting differently than it normally does, with far more traffic or far more websites than usual.",
    action: "Often harmless, like a big update or a new app. If it keeps happening or you don't recognize the device, block it.",
  },
  {
    kind: "setup",
    match: /email password/i,
    meaning: "Home Radar was restored from a backup, and backups never contain your email password. It can't send email until you type it again.",
    action: "Open Settings, find Weekly email, and type the password of your email account again.",
  },
  {
    kind: "exposure",
    match: /expos|open port|port scan/i,
    meaning: "A device on your network is reachable in a way that's riskier than it needs to be.",
    action: "Update the device and turn off features you don't use, like remote access.",
  },
];

// Blocking the device would not help, or would punish it for what it does on its own.
const NOTHING_TO_BLOCK = ["blocked", "deauth", "dns_tried", "dns_using"];

const FALLBACK_GUIDE = {
  kind: "general",
  meaning: "Home Radar noticed something on your network worth a quick look.",
  action: "Check the details, then mark it resolved once you're comfortable.",
};

// True when the changed address is on another network: a laptop out of the house, a VPN or a new router.
const onOtherNetwork = (alert) => isAddressAlert(alert) && / This is a different network than before\. /.test(alert.description || "");

// The appliance starts this alert with "This computer was at {old} and is now at {new}."
function addressAction(alert, guide) {
  if (onOtherNetwork(alert)) return t("If this computer is away from home or using a VPN, change nothing. If it's at home and you have a new router, open Protection to see the steps.");
  const [, old, next] = /^This computer was at (\d+(?:\.\d+){3}) and is now at (\d+(?:\.\d+){3})\. /.exec(alert.description || "") || [];
  const steps = next ? t("Open your router's settings, find the DNS server {old} and change it to {new}. Then open Protection and choose “Yes, I moved it”.", { old, new: next }) : t(guide.action);
  // A friend's home can use the same addresses, so this can't be ruled out from here.
  return `${t("Is this computer away from home right now? Then change nothing. This message goes away when it's back.")} ${steps}`;
}

export function explainAlert(alert) {
  const title = alert?.title || "";
  const guide = isAddressAlert(alert) ? ADDRESS_GUIDE : ALERT_GUIDES.find((entry) => entry.match.test(title)) || FALLBACK_GUIDE;
  return {
    kind: guide.kind,
    meaning: t(guide.meaning),
    action: guide.kind === "address" ? addressAction(alert, guide) : t(guide.action),
    // The page where the whole fix is, if the alert has one.
    page: guide.kind === "address" ? "Protection" : null,
    simulated: /simulated/i.test(alert?.description || ""),
    canBlock: alert?.device_id != null && !NOTHING_TO_BLOCK.includes(guide.kind),
    canTrust: alert?.device_id != null && (guide.kind === "new_device" || guide.kind === "anomaly"),
  };
}

// What each kind of device is called on screen. Every type the backend can report is
// listed here (deviceTypes.test.js reads the backend's own list and checks).
export const DEVICE_TYPES = {
  unknown: "Unknown",
  phone: "Phone",
  tablet: "Tablet",
  laptop: "Laptop",
  computer: "Computer",
  virtual_machine: "Virtual computer",
  server: "Server",
  nas: "Network storage (NAS)",
  storage: "Network storage (NAS)",
  media_server: "Media server",
  router: "Router",
  access_point: "Wi-Fi access point",
  network_switch: "Network switch",
  printer: "Printer",
  camera: "Camera",
  iot_camera: "Camera",
  doorbell: "Doorbell",
  smart_tv: "Smart TV",
  streaming_device: "Streaming device",
  game_console: "Game console",
  smart_speaker: "Smart speaker",
  smart_home_hub: "Smart home hub",
  smart_plug: "Smart plug",
  thermostat: "Thermostat",
  wearable: "Watch or fitness band",
  iot_device: "Smart device",
};

export function deviceTypeLabel(type) {
  if (Object.hasOwn(DEVICE_TYPES, type || "unknown")) return t(DEVICE_TYPES[type || "unknown"]);
  // A type this version doesn't know yet still reads as words.
  const words = (type || "unknown").split("_").map((word) => ({ iot: "IoT", tv: "TV", nas: "NAS" }[word] || word));
  const label = words.join(" ");
  return t(label.charAt(0).toUpperCase() + label.slice(1));
}

// The backend stores this placeholder in `vendor` for phones that hide their
// real hardware address. It is not a maker, so it is never shown as one.
const PRIVATE_MAC_VENDOR = /private\s*\/\s*randomi[sz]ed|randomi[sz]ed mac/i;

const clean = (value) => (typeof value === "string" ? value.trim() : "");

// `vendor_name` is the maker as people say it ("Apple"); `vendor` is the raw registry
// text ("Apple, Inc."), used only when an older appliance doesn't send the other.
function realVendor(device) {
  const vendor = clean(device?.vendor_name) || clean(device?.vendor);
  return PRIVATE_MAC_VENDOR.test(vendor) ? "" : vendor;
}

// True when the device uses a private (randomized) Wi-Fi address. The backend
// says so in `uses_private_address`; the other checks cover older payloads.
export function usesPrivateAddress(device) {
  return Boolean(device?.uses_private_address) || Boolean(device?.mac_randomized) || PRIVATE_MAC_VENDOR.test(clean(device?.vendor));
}

const hasKnownType = (device) => Boolean(device?.device_type) && device.device_type !== "unknown";

// "Phone" -> "phone", but "NAS" and "TV" keep their capitals.
const midSentence = (label) => (/^[A-Z][a-z]+(\s|$)/.test(label) ? label.charAt(0).toLowerCase() + label.slice(1) : label);

// The maker to show for a device: the recognized brand (plus product family
// when known), else the hardware vendor. Empty when nothing real is known.
export function deviceMaker(device) {
  const brand = clean(device?.brand);
  const family = clean(device?.product_family);
  if (brand) return family && !family.toLowerCase().includes(brand.toLowerCase()) ? `${brand} ${family}` : family || brand;
  return family || realVendor(device);
}

// Letters and digits only, so "Anas-iPhone.local" and "Anas iPhone" compare equal.
const nameKey = (value) => clean(value).normalize("NFC").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
const NAME_SOURCES = ["custom_name", "friendly_name", "hostname", "model"];

// The backend's `display_name` is either a real name (one the family typed, or
// one the device announced, tidied up) or an English description it made up
// from the maker and type ("Espressif smart device", "Unknown device").
// Returns "name" or "description" so a description can be shown in the
// reader's language instead.
function displayNameKind(device) {
  const shown = nameKey(device?.display_name);
  if (!shown) return "";
  if (NAME_SOURCES.some((field) => { const source = nameKey(device[field]); return source && source.startsWith(shown); })) return "name";
  if (clean(device.display_name) === "Unknown device") return "description";
  // Every real device payload carries custom_name; with no matching source the name was made up.
  if ("custom_name" in device) return "description";
  const maker = realVendor(device).split(/\s+/)[0].toLowerCase();
  return maker && clean(device.display_name).toLowerCase().startsWith(maker) ? "description" : "name";
}

// In a name the short word is enough: "NAS Synology", not "Almacenamiento en red (NAS) Synology".
const kindInName = (type) => (type === "nas" || type === "storage" ? "NAS" : deviceTypeLabel(type));
const makerAndType = (maker, type) => t("{vendor} {type}", { vendor: maker, type: midSentence(type), Type: type });

// The backend's made-up description. English readers get it as sent, so every page and
// the phone apps say the same words; other languages get the same facts re-worded.
function describedName(device) {
  const sent = clean(device.display_name);
  const type = hasKnownType(device) ? kindInName(device.device_type) : "";
  if (/\(private address\)$/.test(sent) || (sent === "Unknown device" && usesPrivateAddress(device))) return t("{type} (private address)", { type: type || t("Device") });
  if (getLanguage() === "en" || sent === "Unknown device") return t(sent);
  const maker = [clean(device.brand), realVendor(device), clean(device.vendor)].find((name) => name && nameKey(sent).startsWith(nameKey(name)));
  if (!maker) return type || t(sent);
  return type ? makerAndType(maker, type) : t("{vendor} device", { vendor: maker });
}

// Name order: the family's own name or the name the device announced (the
// backend's display_name), or the description the backend made up. Payloads
// without display_name (older appliances): friendly name, hostname and model,
// "<Type> (private address)" for unnamed devices that hide their address,
// maker + type, then "Unknown device".
export function deviceName(device) {
  const kind = displayNameKind(device);
  if (kind === "name") return clean(device.display_name);
  if (kind === "description") return describedName(device);
  const named = clean(device?.custom_name) || clean(device?.friendly_name) || clean(device?.hostname) || clean(device?.model);
  if (named) return named;
  const type = hasKnownType(device) ? kindInName(device.device_type) : "";
  // A private address says nothing about the maker, so the type is the honest name.
  if (usesPrivateAddress(device)) return t("{type} (private address)", { type: type || t("Device") });
  const maker = clean(device?.brand) || realVendor(device);
  if (maker) return type ? makerAndType(maker, type) : maker;
  return type || t("Unknown device");
}

// The name in a report row ({ device_id, name, ...naming fields }) about a device. Lookups
// that no known device made carry the appliance's own words instead of a device.
export function entryName(entry) {
  return clean(entry?.display_name) ? deviceName(entry) : entry?.device_id == null ? t(clean(entry?.name)) : clean(entry.name);
}

// The words the backend uses for each kind of device in a description it makes up
// (TYPE_NOUNS in backend/insights/naming.py), and in alerts of earlier versions.
export const NOUN_TYPES = {
  "smart device": "iot_device", "iot device": "iot_device", "IoT device": "iot_device", "TV": "smart_tv", "smart tv": "smart_tv",
  "access point": "access_point", "camera": "iot_camera", "computer": "computer", "doorbell": "doorbell", "game console": "game_console",
  "laptop": "laptop", "media server": "media_server", "NAS": "nas", "network switch": "network_switch", "phone": "phone", "printer": "printer",
  "router": "router", "server": "server", "smart home hub": "smart_home_hub", "smart plug": "smart_plug", "smart speaker": "smart_speaker",
  "streaming device": "streaming_device", "tablet": "tablet", "thermostat": "thermostat", "virtual machine": "virtual_machine", "wearable": "wearable",
};
const nounType = (words) => NOUN_TYPES[words] || NOUN_TYPES[words.charAt(0).toLowerCase() + words.slice(1)];

// `words` stand for `device` inside a sentence the backend wrote. When they are a
// description it made up, the same description in the reader's language; "" when they
// are (or may be) a name somebody chose. It decides from what is known about this very
// device, never from what a name looks like: "Kids smart device" is a name, because no
// maker is called Kids. A stored sentence can hold an older description ("Acme device",
// before the printer was recognized), so the maker and the kind are enough.
export function describedAs(device, words) {
  const said = clean(words);
  if (!said || !device || NAME_SOURCES.some((field) => nameKey(device[field]) === nameKey(said))) return "";
  if (said === clean(device.display_name)) return displayNameKind(device) === "description" ? deviceName(device) : "";
  const hidden = /^(.+) \(private address\)$/.exec(said);
  if (hidden) {
    const type = nounType(hidden[1]);
    return type || hidden[1] === "Device" ? t("{type} (private address)", { type: type ? kindInName(type) : t("Device") }) : "";
  }
  const maker = [clean(device.brand), realVendor(device), clean(device.vendor)].find((name) => name && said.startsWith(`${name} `));
  if (!maker) return "";
  const kind = said.slice(maker.length + 1);
  if (kind === "device") return t("{vendor} device", { vendor: maker });
  const type = nounType(kind);
  return type ? makerAndType(maker, kindInName(type)) : "";
}

// Names for a list to choose from. Two devices called the same get their address too,
// so nobody has to guess which of four "Espressif smart device" is the lamp.
export function distinctNames(devices, name = deviceName) {
  const names = (devices || []).map(name);
  return names.map((label, index) => (names.indexOf(label) !== names.lastIndexOf(label) && devices[index].ip ? `${label} · ${devices[index].ip}` : label));
}

// True when somebody chose these very words as this device's name.
export function isNameOf(device, words) {
  return clean(device?.display_name) === clean(words) && displayNameKind(device) === "name";
}

// True when the family chose this device's name themselves.
export function hasCustomName(device) {
  return Boolean(clean(device?.custom_name));
}

// The maker part of a device's subtitle. A private address gets a plain hint
// instead of a maker, because the address says nothing about who made it.
export function deviceMakerLabel(device) {
  return deviceMaker(device) || (usesPrivateAddress(device) ? t("Uses a private Wi-Fi address") : t("Unknown maker"));
}

export function deviceSubtitle(device) {
  return `${deviceTypeLabel(device?.device_type)} · ${deviceMakerLabel(device)}`;
}

// Non-breaking space keeps a number on the same line as its noun.
// The noun phrase is translated as a whole ("device" / "devices"), so each language
// supplies its own singular and plural forms.
export function plural(count, word, pluralWord = `${word}s`) {
  return `${count}\u00a0${t(count === 1 ? word : pluralWord)}`;
}

// What a chip maker's parts usually end up in. Phrased as a likelihood: a
// vendor prefix narrows the field, it doesn't identify the product.
const VENDOR_HINTS = [
  [/espressif/i, "Chips from this maker usually power smart plugs, bulbs, and other low-cost smart-home gadgets."],
  [/tuya/i, "This maker's modules usually power budget smart-home gadgets."],
  [/raspberry/i, "Usually a hobby computer someone in the house set up."],
  [/amazon/i, "Usually an Echo speaker, Fire TV, or Kindle."],
  [/apple/i, "Usually an iPhone, iPad, Mac, or Apple TV."],
  [/samsung|lg electronics|vizio|roku|tcl|hisense/i, "Usually a smart TV, streaming stick, or phone."],
  [/google|nest/i, "Usually a Nest speaker, display, camera, or Chromecast."],
  [/hikvision|dahua|wyze|reolink|ring/i, "Usually a security camera or video doorbell."],
  [/nintendo|sony|microsoft/i, "Usually a game console or controller."],
];

export function vendorHint(vendor) {
  const match = VENDOR_HINTS.find(([pattern]) => pattern.test(vendor || ""));
  return match ? t(match[1]) : "";
}

// `protection` is the coverage level from lib/blockStats.js coverage(): "off",
// "unprotected", "partial", "protected", or null while it is unknown. The headline only
// says the home "is protected" when devices really are; otherwise it says what is true.
export function overviewHeadline({ alerts = [], devices = [], score = 100, openAlerts, protection = null, held = false } = {}) {
  const threats = alerts.some((alert) => alert.severity === "critical" && !isAddressAlert(alert));
  const moved = alerts.find(isAddressAlert);
  const pending = devices.filter((device) => device.is_authorized === 0).length;
  // The status count covers every open alert; fall back to the list we were given.
  const open = Number.isFinite(openAlerts) ? Math.max(openAlerts, alerts.length) : alerts.length;
  const unprotected = protection === "off" || protection === "unprotected";
  const strong = score >= 80 && !unprotected && protection !== "partial";
  const lead = unprotected ? t("Home Radar is watching your network.") : strong ? t("Your home is protected.") : t("Home Radar is protecting your home.");
  if (threats) {
    return { tone: "danger", text: open === 1
      ? t("Home Radar caught something. {count}\u00a0alert needs you.", { count: open })
      : t("Home Radar caught something. {count}\u00a0alerts need you.", { count: open }) };
  }
  if (held) return { tone: "warn", held, text: t("Home Radar needs a quick fix.") };
  if (moved) return { tone: "warn", text: onOtherNetwork(moved) ? t("Home Radar is on a different network.") : t("Home Radar needs a quick fix.") };
  if (open) {
    return { tone: "warn", text: `${lead} ${open === 1 ? t("{count}\u00a0alert needs your review.", { count: open }) : t("{count}\u00a0alerts need your review.", { count: open })}` };
  }
  if (pending) {
    return { tone: "warn", text: `${lead} ${pending === 1 ? t("{count}\u00a0device needs your review.", { count: pending }) : t("{count}\u00a0devices need your review.", { count: pending })}` };
  }
  if (protection === "off") return { tone: "warn", text: `${lead} ${t("Protection is turned off.")}` };
  if (protection === "unprotected") return { tone: "warn", text: `${lead} ${t("Your devices aren't protected yet.")}` };
  if (protection === "partial") return { tone: "warn", text: `${lead} ${t("Some devices aren't protected yet.")}` };
  if (!strong) return { tone: "warn", text: `${lead} ${t("A few changes would make it safer.")}` };
  return { tone: "good", text: t("Your home is protected. Nothing needs you right now.") };
}

// Backend errors are written for developers. Turn the ones a household will
// actually hit into something calm, keeping the detail available.
export function friendlyError(message = "", context = "") {
  const text = String(message);
  if (/smtp|sender|recipient/i.test(text)) {
    return t("Weekly email is off. Add your mail server to turn it on.");
  }
  if (/urlopen|ssl|certificate|timed out|timeout|network is unreachable|name or service|temporary failure|connection/i.test(text) || context === "update") {
    return t("Couldn't update just now. The lists you already have keep working. Try again in a while.");
  }
  return t("Something went wrong. Try again in a moment.");
}

// Kept here for existing importers; lib/clock.js decides how a time looks.
export { clockTime as formatClock } from "./lib/clock";

// A catalog match is about a maker's products, never proof that this device is
// affected, so the wording always says so.
export function vulnerabilitySummary(entry) {
  if (!entry) return "";
  if (entry.status === "catalog_matches" && entry.kev_count > 0) {
    const maker = entry.brand || entry.vendor_name || entry.vendor;
    return entry.kev_count === 1
      ? t("{count} known exploited vulnerability affects products from {maker}.", { count: entry.kev_count, maker })
      : t("{count} known exploited vulnerabilities affect products from {maker}.", { count: entry.kev_count, maker });
  }
  return translateBackend(entry.advice || "");
}

export function reportTips({ devices = [], alerts = [], extras = {} } = {}) {
  const tips = [];
  const pending = devices.filter((device) => device.is_authorized === 0);
  if (pending.length) {
    tips.push(pending.length === 1
      ? t("Review {count} new device: mark the ones you recognize as trusted and block the rest.", { count: pending.length })
      : t("Review {count} new devices: mark the ones you recognize as trusted and block the rest.", { count: pending.length }));
  }
  const critical = alerts.filter((alert) => alert.severity === "critical");
  if (critical.length) {
    tips.push(critical.length === 1
      ? t("Handle {count} high-priority alert first. Each one comes with plain-English steps.", { count: critical.length })
      : t("Handle {count} high-priority alerts first. Each one comes with plain-English steps.", { count: critical.length }));
  }
  const vulnerable = (extras.vulnerabilities?.devices || []).find((entry) => entry.status === "catalog_matches" && entry.kev_count > 0);
  if (vulnerable) {
    tips.push(t("Update {name}: {summary} Installing the latest software is the fix.", { name: entryName(vulnerable), summary: vulnerabilitySummary(vulnerable) }));
  }
  if (alerts.some((alert) => WIFI_DISCONNECTS.test(alert.title || ""))) {
    tips.push(t("Turn on \"Protected Management Frames\" (PMF) in your router's Wi-Fi settings to stop knock-off-Wi-Fi attacks."));
  }
  const weakest = devices
    .filter((device) => device.is_authorized !== 2 && (device.trust_score ?? 100) < 60)
    .sort((a, b) => a.trust_score - b.trust_score)[0];
  if (weakest) {
    tips.push(t("Check {name}: its trust score is {score}/100. Update it, or block it if nobody uses it.", { name: deviceName(weakest), score: weakest.trust_score }));
  }
  const tracked = (extras.privacy?.devices || [])[0];
  if (tracked?.tracker_requests > 0) {
    const company = tracked.companies?.[0]?.company;
    tips.push(company
      ? t("{name} contacted tracking companies {count} times today, mostly {company}. Turn off ad personalization and viewing-data sharing in its settings.", { name: entryName(tracked), count: tracked.tracker_requests, company })
      : t("{name} contacted tracking companies {count} times today. Turn off ad personalization and viewing-data sharing in its settings.", { name: entryName(tracked), count: tracked.tracker_requests }));
  }
  const bedtimes = extras.bedtime?.devices;
  if (Array.isArray(bedtimes) && bedtimes.length === 0 && devices.some((device) => ["tablet", "game_console"].includes(device.device_type))) {
    tips.push(t("Set a bedtime for kids' tablets and game consoles so websites and most apps stop on them at night."));
  }
  tips.push(
    t("Change your router's admin password from the factory default and keep its firmware up to date."),
    t("Put visitors and smart-home gadgets on a separate guest Wi-Fi network."),
    t("Turn on automatic updates for phones, laptops, and smart TVs."),
  );
  return tips.slice(0, 3);
}
