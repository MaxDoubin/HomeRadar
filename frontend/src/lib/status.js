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
