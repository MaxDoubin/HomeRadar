import { gradeVerdict, letterGrade } from "../insights";
import { t } from "./i18n";

// The household grade as the appliance reports it (status.security_grade on the
// dashboard, the same calculation as GET /scores/household). A brand-new home has no
// letter yet ("getting_started"): showing an F before anyone has reviewed a device
// would be unfair. Older appliances send only the score, so the letter falls back to it.
export function householdGrade(status = {}) {
  const info = status.security_grade && typeof status.security_grade === "object" ? status.security_grade : null;
  const score = Number.isFinite(status.security_score) ? status.security_score : Number.isFinite(info?.score) ? info.score : 100;
  if (info?.state === "getting_started") {
    return { score, letter: null, gettingStarted: true, verdict: t("No grade yet. Review your devices to get your first grade.") };
  }
  const letter = typeof info?.letter === "string" && info.letter ? info.letter : letterGrade(score);
  return { score, letter, gettingStarted: false, verdict: gradeVerdict(letter) };
}
