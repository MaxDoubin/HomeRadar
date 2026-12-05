import React from "react";
import { t } from "../lib/i18n";
import { trustBand } from "../lib/status";

// Trust score as a labelled band ("Good", "Fair", "Needs attention") with the number beside it.
export function TrustBand({ device, className = "" }) {
  const band = trustBand(device);
  return <span className={`${className} trust-band`.trim()} data-band={band.key} title={band.score === null ? undefined : t("Trust score {score} / 100", { score: band.score })}>
    <span className={`trust-chip ${band.tone}`}>{t(band.label)}</span>
    {band.score !== null && <span className="trust-number">{band.score}</span>}
  </span>;
}
