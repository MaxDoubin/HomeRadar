import React from "react";
import { Devices } from "./Devices";
import LiveView from "./LiveView";

// Everything about the devices at home. `list` and `map` are the props of the two views.
export function DevicesPage({ tab, list, map }) {
  return tab === "map" ? <LiveView {...map} /> : <Devices {...list} />;
}
