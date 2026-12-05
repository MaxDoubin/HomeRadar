// Shared status vocabulary: score tones, alert severities, device authorization states.

export function tone(score) {
  if (score >= 85) return "good";
  if (score >= 65) return "warn";
  return "danger";
}

export function severityInfo(severity) {
  if (severity === "critical" || severity === "danger") return { tone: "danger", label: "Threat" };
  if (severity === "warning" || severity === "warn") return { tone: "warn", label: "Needs review" };
  return { tone: "info", label: "For your information" };
}

export function stateLabel(device) {
  if (device.is_authorized === 1) return { key: "trusted", label: "Trusted" };
  if (device.is_authorized === 2) return { key: "blocked", label: "Blocked" };
  return { key: "pending", label: "Needs review" };
}
