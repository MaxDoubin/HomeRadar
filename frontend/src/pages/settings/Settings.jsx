import React, { useEffect, useState } from "react";
import { api } from "../../api";
import { HouseholdSection } from "./HouseholdSection";
import { PhonesSection } from "./PhonesSection";
import { PresentationSection } from "./PresentationSection";
import { ProtectionSection } from "./ProtectionSection";
import { ThisComputerSection } from "./ThisComputerSection";
import { WeeklyEmailSection } from "./WeeklyEmailSection";

// The Settings page: one component per section, in page order. Health, backups and
// blocklists are loaded here because "Create backup" refreshes all three.
export function Settings({ onRefreshDashboard, onPlayDemoStory, demoStory = {} }) {
  const [health, setHealth] = useState(null);
  const [backups, setBackups] = useState([]);
  const [blocklists, setBlocklists] = useState(null);
  const refreshSystem = () => {
    api("/health").then(setHealth).catch(() => {});
    api("/backups").then((result) => setBackups(result?.backups || [])).catch(() => {});
    api("/blocklists").then(setBlocklists).catch(() => {});
  };
  useEffect(() => { refreshSystem(); }, []);

  return <section className="settings">
    <div className="page-heading"><div><h1>Settings</h1><p className="subtle">Your household, protection, and this computer.</p></div></div>

    <HouseholdSection />

    <ProtectionSection blocklists={blocklists} setBlocklists={setBlocklists} />

    <WeeklyEmailSection />

    <PhonesSection />

    <ThisComputerSection health={health} backups={backups} refreshSystem={refreshSystem} />

    <PresentationSection onRefreshDashboard={onRefreshDashboard} onPlayDemoStory={onPlayDemoStory} demoStory={demoStory} />
  </section>;
}
