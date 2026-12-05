// Sidebar (desktop) and bottom bar (phones). `id` is the page key App.jsx routes on.
export const NAV = [
  { id: "Overview", label: "Home", icon: "home" },
  { id: "Live", label: "Live view", icon: "live" },
  { id: "Devices", label: "Devices", icon: "devices" },
  { id: "Alerts", label: "Alerts", icon: "alerts" },
  { id: "Privacy", label: "Privacy", icon: "privacy" },
  // Reachable from the Privacy page on phones, where the bottom bar has no room.
  { id: "Traffic", label: "Traffic", icon: "traffic", secondary: true },
  { id: "Settings", label: "Settings", icon: "settings" },
];
