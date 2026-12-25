import { t, tc } from "./i18n";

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

// The one alert about Home Radar itself: this computer's address changed. It is recognised by
// what the server sets, never by its words, because a device can choose its own name and
// names appear in the titles and descriptions of other alerts.
export function isAddressAlert(alert) {
  return alert?.alert_key === "address-moved" && alert.device_id == null;
}

// The same for a whole alert. A changed address needs attention, but nobody attacked anything.
export function alertInfo(alert) {
  return isAddressAlert(alert) ? { tone: "warn", label: t("Needs attention") } : severityInfo(alert?.severity);
}

export function stateLabel(device) {
  if (device.is_authorized === 1) return { key: "trusted", label: t("Trusted") };
  if (device.is_authorized === 2) return { key: "blocked", label: t("Blocked") };
  return { key: "pending", label: t("Needs review") };
}

// Trust helpers. The backend sends `trust: { score, factors, status, identification }`
// with every device. The score is a health check: every device starts at 100 and loses
// points only for problems Home Radar has actually seen. Whether the family has approved
// the device is a separate fact (`status`), so a spotless score never means "trusted".

function trustDetails(source) {
  if (source?.trust && typeof source.trust === "object") return source.trust;
  return source && ("factors" in source || "status" in source) ? source : null;
}

export function trustScore(source) {
  for (const value of [trustDetails(source)?.score, source?.trust_score, source?.score]) {
    if (value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value))) return Number(value);
  }
  return null;
}

// "trusted", "unreviewed", "blocked" or "needs_attention" (open alerts or a serious finding).
export function trustStatus(device) {
  const status = trustDetails(device)?.status;
  if (status) return status;
  if (device?.is_authorized === 1) return "trusted";
  if (device?.is_authorized === 2) return "blocked";
  return "unreviewed";
}

// A labelled band for the score. Green is reserved for devices the family has approved:
// an unreviewed or blocked device with nothing wrong reads "No problems seen", never "Good",
// and its 100 stays out of the row so it can't be mistaken for "safe". Once it loses points
// the number is shown, because then it says something.
export function trustBand(device) {
  const score = trustScore(device);
  if (score === null) return { key: "unknown", tone: "neutral", label: t("Not scored yet"), score, showScore: false };
  const status = trustStatus(device);
  if (score < 65) return { key: "attention", tone: "danger", label: tc("trust", "Needs attention"), score, showScore: true };
  if (status === "needs_attention") return { key: "attention", tone: "warn", label: tc("trust", "Needs attention"), score, showScore: true };
  if (score < 85) return { key: "fair", tone: "warn", label: t("Fair"), score, showScore: true };
  if (status === "trusted") return { key: "good", tone: "good", label: tc("trust", "Good"), score, showScore: true };
  if (score < 100) return { key: "unproven", tone: "neutral", label: t("Minor issues"), score, showScore: true };
  return { key: "unproven", tone: "neutral", label: t("No problems seen"), score, showScore: false };
}

// Lowest first puts the devices most worth a look at the top.
export function trustRank(device) {
  const band = trustBand(device);
  const order = { attention: 0, fair: 1, unknown: 2, unproven: 2, good: 3 }[band.key];
  return order * 1000 + (band.score ?? 0);
}

// The stored breakdown as [{ label, points, kind, detail, action }], starting point first.
// The points add up to the score (before it is kept within 0-100). Null when there is none.
export function trustFactors(source) {
  const details = trustDetails(source);
  const factors = Array.isArray(details?.factors) ? details.factors : Array.isArray(source?.factor_list) ? source.factor_list : null;
  if (!factors) return null;
  const list = factors
    .filter((factor) => factor?.label && Number.isFinite(Number(factor.points)))
    .map((factor) => ({
      label: String(factor.label),
      points: Number(factor.points),
      kind: factor.kind === "base" ? "base" : "deduction",
      detail: factor.detail || "",
      action: factor.action || "",
    }));
  return list.length ? list : null;
}

export function signedPoints(points) {
  if (points > 0) return `+${points}`;
  if (points < 0) return `\u2212${Math.abs(points)}`;
  return "0";
}

const IDENTIFICATION_LABELS = {
  "well identified": "Well identified",
  "partly identified": "Partly identified",
  unidentified: "Not identified yet",
};

// How sure Home Radar is about what the device is. A label, never score points.
export function identificationLabel(device) {
  const info = trustDetails(device)?.identification;
  const percent = Math.round((info?.confidence ?? device?.fingerprint_confidence ?? 0) * 100);
  const label = IDENTIFICATION_LABELS[info?.label];
  if (!label) return t("{percent}% confident", { percent });
  return percent > 0 ? t("{label} ({percent}% confident)", { label: t(label), percent }) : t(label);
}
