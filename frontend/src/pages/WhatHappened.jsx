import React from "react";
import { PageTabs } from "../components/PageTabs";
import { t } from "../lib/i18n";
import { TABS } from "../lib/nav";
import { Timeline } from "./Timeline";
import { Traffic } from "./Traffic";

// What Home Radar noticed, and which websites were looked up. `events` and `lookups` are the
// props of the two views.
export function WhatHappened({ tab, onTab, events, lookups }) {
  return <PageTabs label={t("What happened")} tabs={TABS.Timeline} tab={tab} onTab={onTab}>
    {(open) => (open === "lookups" ? <Traffic {...lookups} /> : <Timeline {...events} />)}
  </PageTabs>;
}
