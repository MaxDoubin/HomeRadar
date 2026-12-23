import React, { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { DeviceIcon, Icon } from "../icons";
import { deviceMaker, deviceName, deviceTypeLabel, explainAlert, usesPrivateAddress, vendorHint } from "../insights";
import { DeviceRow } from "../components/DeviceRow";
import { HabitProfile, hourLabel } from "../components/HabitProfile";
import { parseTimestamp, timeAgo } from "../lib/time";
import { localeFor } from "../lib/clock";
import { t, tc } from "../lib/i18n";
import { translateBackend } from "../lib/backendText";

// Kept as named exports of the Live view for existing importers.
export { HabitProfile, timeAgo };

export const SCENARIOS = [
  { kind: "new_device", label: "Unknown device joins", icon: "devices" },
  { kind: "malicious_dns", label: "Dangerous website", icon: "stop" },
  { kind: "deauth", label: "Wi-Fi attack", icon: "wave" },
];
// Offered only when the appliance supports learned habits (feature-detected).
const HABITS_SCENARIO = { kind: "night_upload", label: "Camera awake at 3 AM", icon: "live" };

const MAX_MAP_DEVICES = 13;
const NEW_DEVICE_WINDOW_MS = 24 * 3600 * 1000;
const INTERNET = { x: 50, y: 9 };
const ROUTER = { x: 50, y: 30 };
const RADAR = { x: 22, y: 14 };

// Up to this many devices fit in one row, on a map that is less tall. The rows are set for the
// two heights in live.css: under each icon there is room for a name of three lines and its state.
const ONE_ROW = 6;
const ONE_ROW_Y = 64;
const TOP_Y = 50;
const BOTTOM_Y = 76;

// Two staggered rows. Bottom-row devices sit in the gaps between top-row
// devices and their links curve down through those gaps, so no link ever
// passes underneath another device.
function layoutDevices(devices) {
  const shown = devices.filter((device) => !["router", "access_point"].includes(device.device_type)).slice(0, MAX_MAP_DEVICES);
  if (shown.length <= ONE_ROW) {
    return shown.map((device, index) => {
      const x = shown.length === 1 ? 50 : 14 + (index * 72) / (shown.length - 1);
      return { device, x, y: ONE_ROW_Y, path: `M${ROUTER.x} ${ROUTER.y} L${x} ${ONE_ROW_Y}` };
    });
  }
  const topCount = Math.ceil((shown.length + 1) / 2);
  const top = shown.slice(0, topCount).map((device, index) => {
    const x = 12 + (index * 76) / (topCount - 1);
    return { device, x, y: TOP_Y, path: `M${ROUTER.x} ${ROUTER.y} L${x} ${TOP_Y}` };
  });
  const bottom = shown.slice(topCount).map((device, index) => {
    const x = (top[index].x + top[index + 1].x) / 2;
    return { device, x, y: BOTTOM_Y, path: `M${ROUTER.x} ${ROUTER.y} C${ROUTER.x} ${ROUTER.y + 12} ${x} ${TOP_Y - 14} ${x} ${TOP_Y - 2} L${x} ${BOTTOM_Y}` };
  });
  return [...top, ...bottom];
}

// Real words that are spelled with a hyphen; never split these.
const HYPHENATED_WORDS = /\b(?:wi-fi|e-reader|e-ink|t-mobile|x-box|hi-fi|pi-hole)\b/gi;
const HOSTNAME_STYLE = /^[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)+$/;

// Only a raw hostname like "Moms-MacBook-Air" gets its dashes turned into
// spaces. Friendly names and vendor strings are shown exactly as written.
export function mapLabel(device) {
  const name = deviceName(device);
  if (!device?.hostname || name !== device.hostname || !HOSTNAME_STYLE.test(name)) return name;
  const kept = [];
  const masked = name.replace(HYPHENATED_WORDS, (word) => { kept.push(word); return `~${kept.length - 1}~`; });
  return masked.replace(/[-_]+/g, " ").replace(/~(\d+)~/g, (_, index) => kept[Number(index)]).trim();
}

function routerDevice(devices) {
  return devices.find((device) => ["router", "access_point"].includes(device.device_type));
}

function deviceState(device) {
  if (device.is_authorized === 2) return "blocked";
  if (device.is_authorized === 0) return "pending";
  return "trusted";
}

const stateWord = (state) => (state === "blocked" ? tc("device", "blocked") : state === "pending" ? t("needs review") : t("trusted"));

// Screen readers and tooltips get the full name, type and status; the map only has room for a short label.
// `name` is the label as drawn on the map, with the status right after it as on screen, so
// voice control users can say what they see.
export function nodeDescription(device, name = deviceName(device)) {
  const state = deviceState(device);
  const vars = { name, type: deviceTypeLabel(device.device_type), state: stateWord(state), ip: device.ip };
  return device.ip ? t("{name}, {state}, {type}, {ip}", vars) : t("{name}, {state}, {type}", vars);
}

// The devices the map has no room for, in the same order layoutDevices drops them.
export function hiddenDevices(devices) {
  return devices.filter((device) => !["router", "access_point"].includes(device.device_type)).slice(MAX_MAP_DEVICES);
}

function HiddenDevices({ devices, onSelect }) {
  const [open, setOpen] = useState(false);
  const toggle = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event) => { if (event.key === "Escape") { setOpen(false); toggle.current?.focus(); } };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);
  if (!devices.length) return null;
  return <div className="map-more-wrap">
    <button type="button" ref={toggle} className="map-more" aria-expanded={open} aria-controls="map-hidden-devices" onClick={() => setOpen((value) => !value)}>
      +{devices.length === 1 ? t("1\u00a0more device") : t("{count}\u00a0more devices", { count: devices.length })}
    </button>
    {open && <div id="map-hidden-devices" className="map-more-list" role="group" aria-label={t("Devices not shown on the map")}>
      {devices.map((device) => <button type="button" key={device.id} title={nodeDescription(device)} onClick={() => { setOpen(false); onSelect(device); }}>
        <span className={`device-avatar ${deviceState(device)}`}><DeviceIcon type={device.device_type} /></span>
        <span className="map-more-name">{deviceName(device)}</span>
      </button>)}
    </div>}
  </div>;
}

function LiveMap({ devices, event, filtering, onSelect }) {
  const placed = useMemo(() => layoutDevices(devices), [devices]);
  const router = routerDevice(devices);
  const hidden = useMemo(() => hiddenDevices(devices), [devices]);
  const focusId = event?.device?.id;
  const kind = event?.kind;
  const focus = placed.find((item) => item.device.id === focusId);
  const blockedTarget = kind === "malicious_dns" ? (event.alert?.title || "").split(": ").pop() : "";
  // Each name gets the space up to the next device in its row, so names never overlap.
  const perRow = placed.length <= ONE_ROW ? placed.length : Math.ceil((placed.length + 1) / 2);
  const room = perRow > 1 ? `${(placed.length <= ONE_ROW ? 72 : 76) / (perRow - 1)}%` : undefined;
  return <div className={`live-map${placed.length <= ONE_ROW ? " one-row" : ""}`} role="group" aria-label={t("Map of your home network")}>
    <svg className="map-links" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
      <line x1={INTERNET.x} y1={INTERNET.y} x2={ROUTER.x} y2={ROUTER.y} />
      <line x1={RADAR.x} y1={RADAR.y} x2={ROUTER.x} y2={ROUTER.y} className={`link-radar${filtering === false ? " off" : ""}`} />
      {placed.map(({ device, path }) => <path key={device.id} d={path}
        className={`${deviceState(device)}${device.id === focusId ? ` focus ${kind}` : ""}`} />)}
    </svg>
    <div className="map-node fixed" style={{ left: `${INTERNET.x}%`, top: `${INTERNET.y}%` }}>
      <span className="node-dot"><Icon name="internet" /></span><span className="node-label">{t("Internet")}</span>
    </div>
    <div className={`map-node fixed router${kind === "deauth" ? " under-attack" : ""}`} style={{ left: `${ROUTER.x}%`, top: `${ROUTER.y}%` }}>
      <span className="node-dot"><DeviceIcon name="router" /></span>
      <span className="node-label">{router ? mapLabel(router) : t("Router")}</span>
      {kind === "deauth" && <span key={event.id} className="wifi-waves" aria-hidden="true"><Icon name="wave" /></span>}
    </div>
    <div className={`map-node fixed radar${kind === "malicious_dns" ? " stopping" : ""}`} style={{ left: `${RADAR.x}%`, top: `${RADAR.y}%` }}>
      <span className="node-dot"><DeviceIcon name="radar" /></span>
      <span className="node-label">{t("Home Radar")}</span>
      {filtering !== undefined && <span className="node-meta">{filtering ? t("Checks website lookups") : t("Protection is off")}</span>}
      {kind === "malicious_dns" && blockedTarget && <span key={event.id} className="stop-badge"><Icon name="stop" /> {t("Blocked {target}", { target: blockedTarget })}</span>}
    </div>
    {placed.map(({ device, x, y }) => {
      const state = deviceState(device);
      const isFocus = device.id === focusId;
      return <button key={device.id} type="button"
        className={`map-node ${state}${isFocus ? ` focus ${kind}` : ""}`}
        style={{ left: `${x}%`, top: `${y}%`, "--room": room }} onClick={() => onSelect(device)}
        aria-label={nodeDescription(device, mapLabel(device))} title={nodeDescription(device)}>
        <span className="node-dot"><DeviceIcon type={device.device_type} />{isFocus && kind === "new_device" && <span key={event.id} className="scan-ring" aria-hidden="true" />}</span>
        <span className="node-label">{mapLabel(device)}</span>{" "}
        <span className="node-meta" aria-hidden="true">{state === "blocked" ? t("Blocked") : state === "pending" ? t("Needs review") : device.ip}</span>
      </button>;
    })}
    {kind === "malicious_dns" && focus && <span key={event.id} className="packet" aria-hidden="true" style={{
      "--x0": `${focus.x}%`, "--y0": `${focus.y}%`, "--x1": `${ROUTER.x}%`, "--y1": `${ROUTER.y}%`, "--x2": `${RADAR.x}%`, "--y2": `${RADAR.y}%`,
    }} />}
    <HiddenDevices devices={hidden} onSelect={onSelect} />
  </div>;
}

// Phones: the map shows icons only, so every device is also listed by name below it.
function LiveDeviceList({ devices, onSelect }) {
  const list = devices.filter((device) => !["router", "access_point"].includes(device.device_type));
  if (!list.length) return null;
  return <section className="live-device-list" aria-label={t("Devices on your network")}>
    <h2>{t("Devices on your network")}</h2>
    <div className="panel">{list.map((device) => <DeviceRow key={device.id} device={device} onSelect={onSelect} />)}</div>
  </section>;
}

function useReveal(key, steps) {
  const [shown, setShown] = useState(0);
  useEffect(() => {
    setShown(0);
    if (!key) return undefined;
    const timers = Array.from({ length: steps }, (_, index) => setTimeout(() => setShown(index + 1), 600 * (index + 1)));
    return () => timers.forEach(clearTimeout);
  }, [key, steps]);
  return shown;
}

function Investigation({ event, device, onAct }) {
  const [trust, setTrust] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    let cancelled = false;
    setTrust(null);
    if (device?.id) api(`/devices/${device.id}/trust`).then((result) => { if (!cancelled) setTrust(result); }).catch(() => {});
    return () => { cancelled = true; };
  }, [device?.id, event.id]);
  const score = trust?.score ?? device.trust_score;
  const hint = usesPrivateAddress(device) && !deviceMaker(device) ? t("Uses a private Wi-Fi address") : vendorHint(deviceMaker(device));
  const firstSeen = parseTimestamp(device.first_seen);
  const isNew = !firstSeen || Date.now() - firstSeen.getTime() < NEW_DEVICE_WINDOW_MS;
  const confidence = Math.round((device.fingerprint_confidence || 0) * 100);
  const approved = device.is_authorized === 1;
  const steps = [
    { label: t("Manufacturer"), value: deviceMaker(device) || t("Unknown"), detail: [device.mac ? t("Its hardware address starts with {prefix}.", { prefix: device.mac.slice(0, 8) }) : "", hint].filter(Boolean).join(" ") },
    { label: t("Name"), value: device.hostname || t("No name broadcast"), detail: device.hostname ? t("It announced this name on the network.") : t("Many cheap smart-home gadgets don't announce a name.") },
    { label: t("First seen"), value: timeAgo(device.first_seen), detail: isNew ? t("It hasn't been on this network before.") : t("Home Radar has known about it since {date}.", { date: firstSeen.toLocaleDateString(localeFor(), { month: "long", day: "numeric", year: "numeric" }) }) },
    { label: t("Looks like"), value: deviceTypeLabel(device.device_type), detail: confidence > 0 ? t("{confidence}% confident, based on its manufacturer and how it behaves.", { confidence }) : t("Home Radar can't tell what this is from its manufacturer and behavior.") },
    { label: t("Trust score"), value: score != null ? t("{score} / 100", { score }) : t("Calculating…"), detail: approved ? t("Your family has approved this device.") : t("Devices stay lower until your family approves them.") },
  ];
  // Keep the panel screen-height: explain the manufacturer (the interesting
  // finding) and whichever step was just revealed; the rest show just the value.
  const shown = useReveal(event.id, steps.length + 1);
  const showDetail = (index) => index === 0 || index === shown - 1;
  const state = deviceState(device);
  const act = async (next) => {
    setBusy(next === 2 ? "block" : "trust");
    setError("");
    try {
      await onAct(event.alert, next);
    } catch (err) {
      setError(err.message || t("That didn't work. Try again."));
    } finally {
      setBusy("");
    }
  };
  return <div className="investigation" aria-live="polite">
    <p className="panel-kicker">{state === "pending" ? (shown > steps.length ? t("Investigation complete") : t("Investigating new device…")) : t("Investigation complete")}</p>
    <h2>{deviceName(device)}</h2>
    <p className="mono subtle">{[device.ip, device.mac].filter(Boolean).join(" · ")}</p>
    <ol className="checks">
      {steps.map((step, index) => <li key={step.label} className={index < shown ? "done" : "waiting"}>
        <span className="check-mark">{index < shown && <Icon name="check" />}</span>
        <div><span>{step.label}</span><b>{index < shown ? step.value : "…"}</b>{index < shown && showDetail(index) && <p>{step.detail}</p>}</div>
      </li>)}
    </ol>
    {shown > steps.length && state === "pending" && <div className="verdict warn">
      <b>{t("Not approved by your family yet.")}</b>
      <p>{t("If nobody recognizes it, block it. Home Radar will stop answering its internet requests.")}</p>
      <div className="verdict-actions">
        <button className="danger-button" onClick={() => act(2)} disabled={!!busy}>{busy === "block" ? t("Blocking…") : t("Block this device")}</button>
        <button onClick={() => act(1)} disabled={!!busy}>{busy === "trust" ? t("Saving…") : t("It's mine")}</button>
      </div>
      {error && <p className="inline-error">{error}</p>}
    </div>}
    {state === "blocked" && <div className="verdict blocked"><b>{t("Blocked.")}</b><p>{t("{name} can no longer reach the internet through Home Radar. You can undo this from Devices.", { name: deviceName(device) })}</p></div>}
    {state === "trusted" && <div className="verdict good"><b>{t("Marked as yours.")}</b><p>{t("Home Radar will keep watching it, but won't flag it as new again.")}</p></div>}
  </div>;
}

function BlockedRequest({ event, device }) {
  const guide = explainAlert(event.alert);
  const target = (event.alert?.title || "").split(": ").pop();
  return <div className="investigation" aria-live="polite">
    <p className="panel-kicker">{t("Request stopped")}</p>
    <h2>{t("Blocked {target}", { target })}</h2>
    <p className="subtle">{device
      ? t("{name} tried to open a website that is on a list of dangerous sites. Home Radar refused to look it up, so nothing was loaded.", { name: `${deviceName(device)}${device.ip ? ` (${device.ip})` : ""}` })
      : t("A device on your network tried to open a website that is on a list of dangerous sites. Home Radar refused to look it up, so nothing was loaded.")}</p>
    <dl className="facts">
      <div><dt>{t("From")}</dt><dd>{device ? deviceName(device) : t("Unknown device")}</dd></div>
      <div><dt>{t("To")}</dt><dd className="mono">{target}</dd></div>
      <div><dt>{t("Result")}</dt><dd className="danger-text">{t("Blocked")}</dd></div>
    </dl>
    <div className="verdict"><b>{t("What to do")}</b><p>{guide.action}</p></div>
  </div>;
}

function WifiAttack({ event }) {
  const guide = explainAlert(event.alert);
  return <div className="investigation" aria-live="polite">
    <p className="panel-kicker">{t("Wi-Fi attack detected")}</p>
    <h2>{t("Someone is knocking devices off your Wi-Fi")}</h2>
    <p className="subtle">{guide.meaning}</p>
    <p className="subtle">{t("This is called a deauthentication attack. Cheap tools can send these signals from outside your home, and they don't need your Wi-Fi password.")}</p>
    <div className="verdict"><b>{t("What to do")}</b><p>{guide.action}</p></div>
  </div>;
}

// The hour the event happened, for highlighting its bar. The appliance's own
// hour wins when it reports one (habit bars are in the household's time);
// otherwise the hour of the event's timestamp, never of the current time.
export function eventHour(event) {
  const reported = event?.habits?.local_hour ?? event?.habits?.hour;
  if (Number.isInteger(reported) && reported >= 0 && reported < 24) return reported;
  const when = parseTimestamp(event?.alert?.created_at);
  return when ? when.getHours() : null;
}

function NightActivity({ event, device }) {
  const habits = event.habits || {};
  const hour = eventHour(event);
  return <div className="investigation" aria-live="polite">
    <p className="panel-kicker">{t("Unusual for this device")}</p>
    <h2>{t("{name} is active at an odd hour", { name: device ? deviceName(device) : t("A device") })}</h2>
    <p className="subtle">{translateBackend(habits.explanation, device) || explainAlert(event.alert).meaning}</p>
    <HabitProfile hours={habits.typical_active_hours} highlightHour={hour} />
    <p className="small-note subtle">{t("Bars show when this device is normally active.")}{hour != null && ` ${t("The highlighted bar is {hour}, when this happened.", { hour: hourLabel(hour) })}`}</p>
    {habits.score != null && <dl className="facts"><div><dt>{t("How unusual")}</dt><dd>{t("{score} / 100", { score: Math.round(habits.score * 100) })}</dd></div></dl>}
    <div className="verdict"><b>{t("What to do")}</b><p>{explainAlert(event.alert).action}</p></div>
  </div>;
}

function Timeline({ alerts, deviceCount }) {
  return <div className="timeline">
    <p className="panel-kicker">{t("Recent detections")}</p>
    {alerts.length ? <ol>{alerts.slice(0, 6).map((alert) => <li key={alert.id}>
      <i className={`sev ${alert.severity}`} aria-hidden="true" />
      <div><b>{translateBackend(alert.title, alert.device)}</b><small>{timeAgo(alert.created_at)}{explainAlert(alert).simulated ? ` · ${t("simulated")}` : ""}</small></div>
    </li>)}</ol> : <p className="subtle">{deviceCount === 1 ? t("Nothing suspicious lately. Home Radar is watching 1\u00a0device.") : t("Nothing suspicious lately. Home Radar is watching {count}\u00a0devices.", { count: deviceCount })}</p>}
  </div>;
}

export default function LiveView({ data, event, story, demoAvailable, onRunScenario, onPlayStory, onAct, onSelect }) {
  const devices = data.devices || [];
  const alerts = data.alerts || [];
  const current = event?.device ? devices.find((device) => device.id === event.device.id) || event.device : null;
  const busy = !!event?.pending || story.running;
  const showDemoLabel = story.running || (event && !event.error);
  const [habitsSupported, setHabitsSupported] = useState(false);
  useEffect(() => {
    let cancelled = false;
    api("/habits/summary").then((result) => { if (!cancelled) setHabitsSupported(!!result && typeof result.devices_learning === "number"); }).catch(() => {});
    return () => { cancelled = true; };
  }, []);
  const scenarios = habitsSupported ? [...SCENARIOS, HABITS_SCENARIO] : SCENARIOS;
  let panel = <Timeline alerts={alerts} deviceCount={devices.length} />;
  if (event?.kind === "new_device" && current) panel = <Investigation event={event} device={current} onAct={onAct} />;
  else if (event?.kind === "malicious_dns" && event.alert) panel = <BlockedRequest event={event} device={current} />;
  else if (event?.kind === "deauth" && event.alert) panel = <WifiAttack event={event} />;
  else if (event?.kind === "night_upload" && event.alert) panel = <NightActivity event={event} device={current} />;
  return <section className="live-page" data-testid="live-view">
    <div className="page-heading">
      <div><h1>{t("Live view")}</h1><p className="subtle">{t("The devices on your network, and what Home Radar does when something happens.")}</p></div>
      {showDemoLabel && <span className="demo-label">{t("Demo: simulated events")}</span>}
    </div>
    {demoAvailable && <div className="scenario-bar" role="group" aria-label={t("Demo scenarios")}>
      <span className="scenario-title">{t("Try a scenario (pretend events)")}</span>
      {scenarios.map((scenario) => <button key={scenario.kind} onClick={() => onRunScenario(scenario.kind)} disabled={busy}
        className={event?.kind === scenario.kind ? "selected" : ""}>
        <Icon name={scenario.icon} />{t(scenario.label)}
      </button>)}
      <button className="primary" onClick={onPlayStory} disabled={busy}><Icon name="play" />{story.running ? t("Playing {step} of {total}…", { step: story.step, total: SCENARIOS.length }) : t("Play demo story")}</button>
    </div>}
    {event?.error && <p className="inline-error" role="alert">{event.error}</p>}
    <div className="live-layout">
      <LiveMap devices={devices} event={event?.error ? null : event} filtering={data.status?.dns_enabled} onSelect={onSelect} />
      <aside className="live-panel">{panel}</aside>
    </div>
    <LiveDeviceList devices={devices} onSelect={onSelect} />
  </section>;
}
