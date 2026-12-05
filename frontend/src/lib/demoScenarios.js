// The demo attack scenarios. Kept apart from the Live view so the app shell can
// script the demo story without pulling the (lazy-loaded) Live view into the
// main bundle.
export const SCENARIOS = [
  { kind: "new_device", label: "Unknown device joins", icon: "devices" },
  { kind: "malicious_dns", label: "Malware connection", icon: "stop" },
  { kind: "deauth", label: "Wi-Fi attack", icon: "wave" },
];
