import React from "react";
import { t } from "../lib/i18n";
import { trustBand } from "../lib/status";

// The trust score as a labelled band ("Good", "Fair", "Needs attention") with the number
// beside it. A device nobody has approved shows "No problems seen" without the number.
export function TrustBand({ device, className = "" }) {
  const band = trustBand(device);
  const title = band.score === null ? undefined
    : band.showScore ? t("Trust score {score} / 100", { score: band.score })
      : t("No problems seen so far ({score} / 100), but nobody has approved this device.", { score: band.score });
  return <span className={`${className} trust-band`.trim()} data-band={band.key} title={title}>
    <span className={`trust-chip ${band.tone}`}>{band.label}</span>
    {band.showScore && <span className="trust-number">{band.score}</span>}
  </span>;
}
