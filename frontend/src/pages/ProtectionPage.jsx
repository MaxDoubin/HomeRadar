import React from "react";
import { Privacy } from "./Privacy";
import { Protection } from "./Protection";

// What Home Radar does for the family, and who tracks them. `protection` and `privacy` are
// the props of the two views.
export function ProtectionPage({ tab, protection, privacy }) {
  return tab === "privacy" ? <Privacy {...privacy} /> : <Protection {...protection} />;
}
