import React from "react";
import { PageTabs } from "../components/PageTabs";
import { t } from "../lib/i18n";
import { TABS } from "../lib/nav";
import { Privacy } from "./Privacy";
import { Protection } from "./Protection";

// What Home Radar does for the family, and who tracks them. `protection` and `privacy` are
// the props of the two views.
export function ProtectionPage({ tab, onTab, protection, privacy }) {
  return <PageTabs label={t("Protection")} tabs={TABS.Protection} tab={tab} onTab={onTab}>
    {(open) => (open === "privacy" ? <Privacy {...privacy} /> : <Protection {...protection} />)}
  </PageTabs>;
}
