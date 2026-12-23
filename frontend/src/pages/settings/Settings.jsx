import React, { useEffect, useState } from "react";
import { api } from "../../api";
import { t } from "../../lib/i18n";
import { ALWAYS_REACHABLE, AlwaysReachableSection } from "./AlwaysReachableSection";
import { HouseholdSection } from "./HouseholdSection";
import { PhonesSection } from "./PhonesSection";
import { PresentationSection } from "./PresentationSection";
import { ProtectionSection } from "./ProtectionSection";
import { ThisComputerSection } from "./ThisComputerSection";
import { WeeklyEmailSection } from "./WeeklyEmailSection";

const SECTIONS = [
  { id: "household", label: "Household" },
  { id: "protection", label: "Protection" },
  { id: ALWAYS_REACHABLE, label: "Always reachable" },
  { id: "email", label: "Weekly email" },
  { id: "phones", label: "Phones & tablets" },
  { id: "computer", label: "This computer" },
  { id: "presentation", label: "Presentation mode" },
];

function showSection(id) {
  const heading = document.getElementById(`settings-${id}-title`);
  const section = document.getElementById(`settings-${id}`);
  section?.scrollIntoView?.({ block: "start" });
  heading?.focus({ preventScroll: true });
}

function jumpTo(event, id) {
  event.preventDefault();
  showSection(id);
}

// The Settings page: one component per section, in page order. Settings, health, backups
// and blocklists are loaded here because several sections share (and refresh) them.
// `section` opens the page at one of them, for a link from another page.
export function Settings({ section = "", onNavigate, onRefreshDashboard, onPlayDemoStory, demoStory = {} }) {
  const [settings, setSettings] = useState(null);
  const [settingsError, setSettingsError] = useState("");
  const [health, setHealth] = useState(null);
  const [backups, setBackups] = useState([]);
  const [blocklists, setBlocklists] = useState(null);
  const refreshSystem = () => {
    api("/health").then(setHealth).catch(() => {});
    api("/backups").then((result) => setBackups(result?.backups || [])).catch(() => {});
    api("/blocklists").then(setBlocklists).catch(() => {});
  };
  useEffect(() => {
    refreshSystem();
    api("/settings").then(setSettings).catch(() => setSettingsError(t("Couldn't load your saved settings. What you see below may not be up to date.")));
  }, []);

  // Once the settings are there: the sections above it have grown to their full height.
  const loaded = Boolean(settings || settingsError);
  useEffect(() => { if (section && loaded) showSection(section); }, [section, loaded]);

  return <section className="settings">
    <div className="page-heading"><div><h1>{t("Settings")}</h1><p className="subtle">{t("Your household, protection, and this computer.")}</p></div></div>

    <div className="settings-index" role="group" aria-label={t("Jump to a section")}>
      {SECTIONS.map((section) => <a key={section.id} href={`#settings-${section.id}`} onClick={(event) => jumpTo(event, section.id)}>{t(section.label)}</a>)}
    </div>

    <HouseholdSection settings={settings} setSettings={setSettings} settingsError={settingsError} />

    <ProtectionSection blocklists={blocklists} setBlocklists={setBlocklists} settings={settings} setSettings={setSettings} />

    <AlwaysReachableSection onNavigate={onNavigate} />

    <WeeklyEmailSection settings={settings} setSettings={setSettings} />

    <PhonesSection />

    <ThisComputerSection health={health} backups={backups} refreshSystem={refreshSystem} />

    <PresentationSection onRefreshDashboard={onRefreshDashboard} onPlayDemoStory={onPlayDemoStory} demoStory={demoStory} />
  </section>;
}
