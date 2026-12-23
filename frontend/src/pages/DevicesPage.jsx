import React from "react";
import { PageTabs } from "../components/PageTabs";
import { t } from "../lib/i18n";
import { TABS } from "../lib/nav";
import { Devices } from "./Devices";
import LiveView from "./LiveView";

// Everything about the devices at home. `list` and `map` are the props of the two views.
export function DevicesPage({ tab, onTab, list, map }) {
  return <PageTabs label={t("Devices")} tabs={TABS.Devices} tab={tab} onTab={onTab}>
    {(open) => (open === "map" ? <LiveView {...map} /> : <Devices {...list} />)}
  </PageTabs>;
}
