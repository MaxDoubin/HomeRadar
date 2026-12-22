import React from "react";
import { letterGrade } from "../insights";
import { Icon } from "../icons";
import { t } from "../lib/i18n";
import { tone } from "../lib/status";

// `letter` is the appliance's own grade when it sent one; `pending` means there is no
// grade yet (nothing has been reviewed), so the ring stays empty instead of showing an F.
export function GradeMark({ score, letter, pending = false }) {
  const radius = 44;
  const circumference = 2 * Math.PI * radius;
  const grade = letter || letterGrade(score);
  if (pending) {
    return <div className="grade-mark pending">
      <svg viewBox="0 0 100 100" aria-hidden="true"><circle className="track" cx="50" cy="50" r={radius} /></svg>
      <strong data-testid="household-grade" aria-label={t("No grade yet")}>–</strong>
    </div>;
  }
  return <div className={`grade-mark ${tone(score)}`}>
    <svg viewBox="0 0 100 100" aria-hidden="true">
      <circle className="track" cx="50" cy="50" r={radius} />
      <circle className="value" cx="50" cy="50" r={radius} strokeDasharray={circumference} strokeDashoffset={circumference * (1 - score / 100)} />
    </svg>
    <strong data-testid="household-grade">{grade}</strong>
    {tone(score) === "good" && <span className="grade-check" aria-hidden="true"><Icon name="check" /></span>}
  </div>;
}
