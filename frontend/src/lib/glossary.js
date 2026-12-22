import { t, tc } from "./i18n";

// Plain-English, one-sentence definitions for the technical words Settings uses.
// The English text is the i18n key: components call glossaryEntry(term) to get translated text.
// Keep each definition to a single short sentence a parent could repeat to a child.
export const GLOSSARY = {
  dns: {
    label: "DNS",
    definition: "DNS is the internet's address book: it turns a website name like example.com into the number a computer needs to reach it.",
  },
  upstream_dns: {
    label: "upstream DNS",
    definition: "The upstream DNS is the outside address book Home Radar asks when it doesn't already know a website's address.",
  },
  blocklist: {
    label: "blocklist",
    definition: "A blocklist is a list of websites known for malware, scams, or tracking that Home Radar refuses to let your devices open.",
  },
  mac: {
    label: "MAC address",
    definition: "A MAC address is a code built into a device's network hardware, a bit like a serial number that identifies it on your Wi-Fi.",
  },
  ip: {
    label: "IP address",
    definition: "An IP address is the number your router gives a device so other devices on the network can find it, like 192.168.1.20.",
  },
  cve: {
    label: "CVE",
    definition: "A CVE is the public ID number, like CVE-2024-12345, given to one specific security flaw so everyone can talk about the same problem.",
  },
  cisa: {
    label: "CISA",
    definition: "CISA is the U.S. government's cybersecurity agency, and it publishes the list of flaws that attackers are using right now.",
  },
  pairing_code: {
    label: "pairing code",
    definition: "A pairing code is a short one-time number you type into a phone to connect it to Home Radar, and it stops working after a few minutes.",
  },
  token: {
    label: "token",
    definition: "A token is a secret key stored on a phone or browser that proves it is allowed to use Home Radar without asking for a password each time.",
  },
  backup: {
    label: "backup",
    definition: "A backup is a saved copy of Home Radar's information that you can keep safe in case this computer has a problem.",
  },
};

// Returns { label, definition } for a term, translated into the current language.
export function glossaryEntry(term) {
  const entry = GLOSSARY[term];
  return entry ? { label: tc("glossary", entry.label), definition: t(entry.definition) } : null;
}
