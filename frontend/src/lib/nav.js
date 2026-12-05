// Sidebar (desktop) and bottom bar (phones). `id` is the page key App.jsx routes on.
// `more: true` items live in the phone "More" sheet (components/MoreMenu.jsx) so the
// bottom bar keeps at most five tabs; on desktop they are ordinary sidebar entries.
export const NAV = [
  { id: "Overview", label: "Home", icon: "home" },
  { id: "Live", label: "Live view", icon: "live" },
  { id: "Devices", label: "Devices", icon: "devices" },
  { id: "Alerts", label: "Alerts", icon: "alerts" },
  { id: "Family", label: "Family", icon: "devices", more: true },
  { id: "Timeline", label: "What happened", icon: "report", more: true },
  { id: "Protection", label: "Protection", icon: "shield", more: true },
  { id: "Privacy", label: "Privacy", icon: "privacy", more: true },
  { id: "Traffic", label: "Traffic", icon: "traffic", more: true },
  { id: "Health", label: "Internet health", icon: "internet", more: true },
  { id: "Settings", label: "Settings", icon: "settings", more: true },
];

export const MORE_ITEMS = NAV.filter((item) => item.more);
