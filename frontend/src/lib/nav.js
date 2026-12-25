// Sidebar (desktop) and bottom bar (phones). `id` is the page key App.jsx routes on.
// `more: true` items live in the phone "More" sheet (components/MoreMenu.jsx) so the
// bottom bar keeps at most five tabs; on desktop they are ordinary sidebar entries.
export const NAV = [
  { id: "Overview", label: "Home", icon: "home" },
  { id: "Family", label: "Family", icon: "family" },
  { id: "Devices", label: "Devices", icon: "devices" },
  { id: "Alerts", label: "Alerts", icon: "alerts" },
  { id: "Protection", label: "Protection", icon: "shield", more: true },
  { id: "Timeline", label: "What happened", icon: "report", more: true },
  { id: "Health", label: "Internet health", icon: "internet", more: true },
  { id: "Settings", label: "Settings", icon: "settings", more: true },
];

export const MORE_ITEMS = NAV.filter((item) => item.more);

// Pages with more than one view (components/PageTabs.jsx). The first tab opens by itself.
//   slot         the tab is only there when a feature has put a file into that slot
//   parentsOnly  names people, websites or both, so a phone that may only look is told so
export const TABS = {
  Devices: [{ tab: "list", label: "List" }, { tab: "map", label: "Live map" }],
  Protection: [{ tab: "protection", label: "Protection" }, { tab: "privacy", label: "Privacy", parentsOnly: true }],
  Timeline: [{ tab: "events", label: "Events" }, { tab: "lookups", label: "Website lookups", parentsOnly: true }],
};

// Pages of the longer menu, and parts of them that went somewhere else. Buttons, notes and
// other features may keep using the old names.
export const PAGE_ALIASES = {
  Live: "Devices#map",
  Privacy: "Protection#privacy",
  Traffic: "Timeline#lookups",
  "Traffic#website-check": "Protection#website-check",
};

// Where navigate(next, section) leads: { page, tab, section }. `section` names a tab of the
// page, such as "map", or a part of it to open at, such as "email" in Settings.
export function resolvePlace(next, section = "") {
  const [page, hash = ""] = (PAGE_ALIASES[`${next}#${section}`] || PAGE_ALIASES[next] || next).split("#");
  if (!NAV.some((item) => item.id === page)) return { page: "Overview", tab: "", section: "" };
  const tabs = TABS[page] || [];
  const wanted = hash || section;
  const isTab = tabs.some((item) => item.tab === wanted);
  return { page, tab: isTab ? wanted : tabs[0]?.tab || "", section: isTab ? (hash ? section : "") : wanted };
}

// The name of what is open, for the title of the browser tab. A page's first view is the page.
export function placeLabel({ page, tab }) {
  const at = (TABS[page] || []).findIndex((item) => item.tab === tab);
  return at > 0 ? TABS[page][at].label : NAV.find((item) => item.id === page)?.label || page;
}
