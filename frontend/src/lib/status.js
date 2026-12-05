import { t } from "./i18n";

// Shared status vocabulary: score tones, alert severities, device authorization states.

export function tone(score) {
  if (score >= 85) return "good";
  if (score >= 65) return "warn";
  return "danger";
}

export function severityInfo(severity) {
  if (severity === "critical" || severity === "danger") return { tone: "danger", label: t("Threat") };
  if (severity === "warning" || severity === "warn") return { tone: "warn", label: t("Needs review") };
  return { tone: "info", label: t("For your information") };
}

export function stateLabel(device) {
  if (device.is_authorized === 1) return { key: "trusted", label: t("Trusted") };
  if (device.is_authorized === 2) return { key: "blocked", label: t("Blocked") };
  return { key: "pending", label: t("Needs review") };
}

// Trust score helpers. The score starts at TRUST_BASELINE and each factor adds or removes points.
export const TRUST_BASELINE = 50;

// Prefer the explained score (`device.trust`, sent together with its factors) over the bare column.
export function trustScore(device) {
  const explained = device?.trust;
  if (explained?.factors && Number.isFinite(Number(explained.score))) return Number(explained.score);
  const score = Number(device?.trust_score);
  return Number.isFinite(score) ? score : null;
}

// A labelled band for the score. Devices the household trusts never get an alarming tone:
// the household's decision outranks the number, so anything below "Good" stays neutral.
export function trustBand(device) {
  const score = trustScore(device);
  if (score === null) return { key: "unknown", tone: "neutral", label: t("Not scored yet"), score };
  const trusted = device?.is_authorized === 1;
  if (score >= 85) return { key: "good", tone: "good", label: t("Good"), score };
  if (score >= 65) return { key: "fair", tone: trusted ? "neutral" : "warn", label: t("Fair"), score };
  return { key: "attention", tone: trusted ? "neutral" : "danger", label: t("Needs attention"), score };
}

// Normalises factors ({ name: points } or [{ label, points }]) to [{ label, points }]; null when absent.
export function trustFactors(source) {
  const factors = source?.factors;
  if (!factors || typeof factors !== "object") return null;
  const entries = Array.isArray(factors)
    ? factors.map((f) => [f?.label ?? f?.name ?? f?.reason, f?.points ?? f?.delta ?? f?.value])
    : Object.entries(factors);
  return entries
    .filter(([label, points]) => label && Number.isFinite(Number(points)))
    .map(([label, points]) => {
      const text = t(String(label));
      return { label: text.charAt(0).toUpperCase() + text.slice(1), points: Number(points) };
    });
}

export function signedPoints(points) {
  if (points > 0) return `+${points}`;
  if (points < 0) return `\u2212${Math.abs(points)}`;
  return "0";
}
