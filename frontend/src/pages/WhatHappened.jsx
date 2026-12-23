import React from "react";
import { Timeline } from "./Timeline";
import { Traffic } from "./Traffic";

// What Home Radar noticed, and which websites were looked up. `events` and `lookups` are the
// props of the two views.
export function WhatHappened({ tab, events, lookups }) {
  return tab === "lookups" ? <Traffic {...lookups} /> : <Timeline {...events} />;
}
