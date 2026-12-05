import React, { useEffect, useState } from "react";
import { api } from "../api";
import { DeviceIcon } from "../icons";
import { deviceName, deviceTypeLabel } from "../insights";
import { stateLabel, tone } from "../lib/status";
import { t } from "../lib/i18n";
import { timeAgo } from "../lib/time";
import { BandwidthSparkline } from "./BandwidthSparkline";

export function DeviceRow({ device, onSelect, showBandwidth, owner }) {
  const state = stateLabel(device);
  const [bandwidth, setBandwidth] = useState(null);
  useEffect(() => {
    if (!showBandwidth) return;
    let cancelled = false;
    api(`/devices/${device.id}/traffic/timeseries?hours=24`)
      .then((result) => { if (!cancelled) setBandwidth(result.buckets); })
      .catch(() => { if (!cancelled) setBandwidth([]); });
    return () => { cancelled = true; };
  }, [device.id, showBandwidth]);
  return <button className={`device-row${showBandwidth ? " wide" : ""}`} title={deviceName(device)} onClick={() => onSelect(device)}>
    <span className={`device-avatar ${state.key}`}><DeviceIcon type={device.device_type} /></span>
    <span className="device-main"><strong>{deviceName(device)}</strong><small>{deviceTypeLabel(device.device_type)} · {device.vendor || t("Unknown maker")} · <span className="mono">{device.ip}</span>{owner && <span className="owner-chip" title={t("Belongs to {name}", { name: owner.name })}>{owner.emoji && <span aria-hidden="true">{owner.emoji} </span>}{owner.name}</span>}</small></span>
    <span className={`status ${state.key}`}>{t(state.label)}</span>
    <span className={`trust ${tone(device.trust_score)}`}>{device.trust_score}</span>
    <span className="last-seen">{timeAgo(device.last_seen)}</span>
    {showBandwidth && <span className="bandwidth-cell"><BandwidthSparkline buckets={bandwidth} /></span>}
  </button>;
}
