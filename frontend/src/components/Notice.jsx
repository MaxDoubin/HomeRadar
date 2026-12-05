import React from "react";
import { t } from "../lib/i18n";

export function Notice({ tone: kind = "info", text, detail }) {
  if (!text) return null;
  return <div className={`notice ${kind}`} role="status"><p>{text}</p>{detail && detail !== text && <details><summary>{t("Details")}</summary><p className="mono">{detail}</p></details>}</div>;
}
