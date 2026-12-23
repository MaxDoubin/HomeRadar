import React, { useCallback, useEffect, useRef, useState } from "react";
import { AddressChoice, AddressConfirmed, AddressMoved, AddressNotFound } from "../components/AddressMoved";
import { DnsSetupGuide } from "../components/DnsSetupGuide";
import { Fold } from "../components/Fold";
import { MacHoldsBack, MacLetsGo, macLetsGoText } from "../components/MacHoldsBack";
import { RescueCardButton } from "../components/RescueCard";
import { AllowedWebsites } from "../components/DeviceProtection";
import { Slot } from "../components/Slot";
import { WebsiteCheck } from "../components/WebsiteCheck";
import { WhatToBlock } from "../components/WhatToBlock";
import { Icon } from "../icons";
import { entryName, plural } from "../insights";
import { openAt } from "../lib/openAt";
import { addressMoved, addressWaiting, getProtectionStatus, macHoldsBack, runProtectionSelfTest } from "../lib/protectionApi";
import { t } from "../lib/i18n";
import { tServer } from "../lib/backendText";
import { timeAgo } from "../lib/time";

// One calm description per level. "off" never claims anything is protected.
const LEVELS = {
  protected: { tone: "good", icon: "shield", title: "Your devices are protected" },
  partial: { tone: "warn", icon: "shield", title: "Some devices aren't protected yet" },
  unprotected: { tone: "warn", icon: "shield", title: "Your devices aren't protected yet" },
  off: { tone: "off", icon: "stop", title: "Protection is turned off" },
};
const COVERAGE = {
  covered: { label: "Protected", tone: "good", order: 2 },
  not_covered: { label: "Not yet", tone: "warn", order: 0 },
  unknown: { label: "Not sure yet", tone: "muted", order: 1 },
};

const WAITING_CHECK_MS = 20_000;
const GOOD_NEWS_MS = 3 * 60_000; // by then the devices that can be found are in the list

// "Your Mac lets Home Radar through now" only stands above a page with nothing else to say.
const goodNewsFits = (status) => status.lan_access?.state === "ok" && !addressMoved(status) && !addressWaiting(status)
  && status.address?.state !== "no_network" && !(status.address?.choices?.length > 1);
// More devices than this stand behind one line, so the cards below are not a long way down.
const FEW_DEVICES = 3;

// The answer in a few words: the heading of the page's main panel, also read aloud when it changes.
export function protectionTitle(status) {
  const waiting = addressWaiting(status);
  if (macHoldsBack(status)) return t("Your Mac is holding Home Radar back");
  if (addressMoved(status)) return status.address.other_network ? t("Home Radar is on a different network") : t("Home Radar's address changed");
  if (waiting) return waiting.overdue ? t("Your devices haven't found the new address yet") : t("Waiting for your devices");
  if (status.level !== "off" && status.dns?.listening && status.address?.state === "no_network") return t("Home Radar isn't connected to your network");
  return t((LEVELS[status.level] || LEVELS.off).title);
}

export function DeviceCoverageList({ devices }) {
  const sorted = [...devices].sort((a, b) => (COVERAGE[a.coverage]?.order ?? 1) - (COVERAGE[b.coverage]?.order ?? 1));
  return <ul className="coverage-list">{sorted.map((device) => {
    const info = COVERAGE[device.coverage] || COVERAGE.unknown;
    return <li key={device.device_id}>
      <span><strong>{entryName(device)}</strong><small>{device.ip}{device.ip ? " · " : ""}{device.last_query_at ? t("last website lookup {when}", { when: timeAgo(device.last_query_at) }) : t("no website lookups seen yet")}</small></span>
      <span className={`coverage-pill ${info.tone}`}>{t(info.label)}</span>
    </li>;
  })}</ul>;
}

export function SelfTestResults({ result }) {
  if (!result) return null;
  const rows = [result.allowed_test, result.blocked_test].filter(Boolean);
  const tone = result.ok ? "good" : "warn";
  return <div className={`selftest-result ${tone}`}>
    <p className="selftest-summary"><Icon name={result.ok ? "check" : "alerts"} /><span>{tServer(result.summary)}</span></p>
    {rows.length > 0 && <ul className="selftest-checks">{rows.map((row, index) => <li key={index}>
      <span className={`coverage-pill ${row.passed ? "good" : "warn"}`}>{row.passed ? t("Passed") : t("Didn't pass")}</span>
      <span><strong>{row.name}</strong>{row.detail && <small>{tServer(row.detail)}</small>}</span>
    </li>)}</ul>}
  </div>;
}

// Six parts, always in this order, whatever features add to them (slots/README.md): is it
// working, is this website all right, a page looks broken, what to block, what always stays
// open, and setting up devices. A part nobody has filled draws nothing. When the first answer
// can't be had, only what is about it is missing: a website can still be checked and allowed.
// `openAlerts` is the number of open alerts and `lanAccess` whether a Mac lets Home Radar through:
// when one of them changes, so may the answer on this page.
// `section` is the card a link from another page asked for, such as "website-check".
// `simulated` says that the household is a demo.
export function Protection({ openAlerts = 0, lanAccess, section = "", devices: household, onNavigate, simulated = false }) {
  const [status, setStatus] = useState(null);
  const [answered, setAnswered] = useState(false); // the first answer is there, or won't come
  const [error, setError] = useState("");
  const [testing, setTesting] = useState(false);
  const [test, setTest] = useState(null);
  const [testError, setTestError] = useState("");
  const [confirmed, setConfirmed] = useState(null); // { address, reprint } once the family said so
  const [freed, setFreed] = useState(false); // the Mac just let Home Radar through again
  const [allowances, setAllowances] = useState(0); // a website was allowed on this page: read the list again
  const [news, setNews] = useState("");
  const shown = useRef(null);
  const page = useRef(null);
  // Whoever had the focus in a notice that goes away continues at what takes its place.
  const focusLost = useRef(false);
  const focusIn = (id) => Boolean(document.activeElement?.closest(`[data-testid=${id}]`));
  useEffect(() => {
    shown.current = status;
    if (!focusLost.current) return;
    focusLost.current = false;
    const next = page.current?.querySelector("[data-testid=mac-lets-go], .protection-hero h2");
    if (next) openAt(next);
  }, [status, freed]);
  useEffect(() => {
    if (!freed) return undefined;
    const timer = setTimeout(() => { focusLost.current = focusIn("mac-lets-go"); setFreed(false); }, GOOD_NEWS_MS);
    return () => clearTimeout(timer);
  }, [freed]);
  const load = useCallback(() => {
    setError("");
    return getProtectionStatus().then(setStatus).catch((err) => { setStatus(null); setError(err.message || "error"); }).finally(() => setAnswered(true));
  }, []);
  useEffect(() => { load(); }, [load]);
  // The page may stay open for days. Look again when an alert came or went, when someone comes
  // back to this tab, and every few seconds while devices are finding a new address or a Mac
  // holds Home Radar back. A failed look changes nothing on the page; what is new is read aloud.
  const refresh = useCallback((pressed = false) => getProtectionStatus().then((next) => {
    const title = protectionTitle(next);
    const over = macHoldsBack(shown.current) && !macHoldsBack(next);
    const free = over && goodNewsFits(next);
    if (over) focusLost.current = pressed || focusIn("mac-holds-back");
    // What gets the focus is read anyway.
    if (over && focusLost.current) setNews("");
    else if (free) setNews(macLetsGoText());
    else if (shown.current && protectionTitle(shown.current) !== title) setNews(title);
    if (free) setFreed(true);
    else if (!goodNewsFits(next)) setFreed(false);
    if (macHoldsBack(next)) setConfirmed(null); // an older thank-you must not come back later and take the focus
    setError("");
    setStatus(next);
  }).catch(() => {}), []);
  const liveKey = `${openAlerts}:${lanAccess}`;
  const firstKey = useRef(liveKey);
  useEffect(() => {
    if (firstKey.current === liveKey) return;
    firstKey.current = liveKey;
    refresh();
  }, [liveKey, refresh]);
  useEffect(() => {
    const onVisible = () => { if (document.visibilityState === "visible") refresh(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [refresh]);
  const waiting = addressWaiting(status);
  const held = macHoldsBack(status);
  const isWaiting = Boolean(waiting) || held;
  useEffect(() => {
    if (!isWaiting) return undefined;
    const timer = setInterval(() => { if (document.visibilityState !== "hidden") refresh(); }, WAITING_CHECK_MS);
    return () => clearInterval(timer);
  }, [isWaiting, refresh]);

  const runTest = async () => {
    setTesting(true);
    setTest(null);
    setTestError("");
    try {
      setTest(await runProtectionSelfTest());
      load();
    } catch (err) {
      setTestError(err.status === 429 ? t("A test is already running. Give it a few seconds, then try again.") : t("The test couldn't run. Check that Home Radar is running, then try again."));
    } finally {
      setTesting(false);
    }
  };

  const onConfirmed = async (address) => { await load(); setConfirmed({ address: address.address, reprint: true }); };
  // Choosing between two addresses: a card printed before showed the first one.
  const onChosen = async (address) => { await load(); setConfirmed({ address: address.address, reprint: address.address !== status.address.choices[0] }); };

  useEffect(() => {
    const heading = section && answered && document.getElementById(`${section}-title`);
    return heading ? openAt(heading) : undefined;
  }, [section, answered]);
  // When the answer comes after all, a part that broke without it gets its chance.
  const reload = useCallback(() => refresh(), [refresh]); // a part may hand its click over: that is no news about a Mac
  const added = (card) => <Slot news={Boolean(status)} name="protection" only={(entry) => entry.card === card} status={status} reload={reload} onNavigate={onNavigate} />;
  const goToSetup = () => {
    const heading = page.current?.querySelector(".dns-guide h2, .dns-guide h3");
    if (!heading) return;
    const folded = heading.closest("details");
    if (folded) folded.open = true;
    openAt(heading);
  };

  const level = LEVELS[status?.level] || LEVELS.off;
  const devices = status?.devices || [];
  const total = status?.total_devices ?? devices.length;
  const covered = status?.protected_devices ?? 0;
  const percent = total ? Math.round((covered / total) * 100) : 0;
  const dns = status?.dns;
  const moved = addressMoved(status);
  // Also after a reload, for as long as the devices are still looking.
  const goodNews = freed && goodNewsFits(status);
  const thanks = confirmed || (waiting && { address: status.address.address, reprint: true });
  const choices = !held && covered > 0 && status.level !== "off" ? status.address?.choices || [] : [];
  // A new address means new setup steps, so the guide loads them again.
  const guideKey = `${status?.address?.address}:${status?.address?.expected}`;

  return <section ref={page} className="protection-page" data-testid="protection-page">
    <p className="sr-only" role="status" data-testid="protection-news">{news}</p>
    <div className="page-heading">
      <div><h1>{t("Am I protected?")}</h1><p className="subtle">{t("Home Radar blocks ads, trackers and dangerous sites for devices that use it for website lookups.")}</p></div>
    </div>
    {error && <div className="panel empty-state"><Icon name="shield" /><h2>{t("Couldn't check your protection")}</h2><p className="subtle">{t("Home Radar didn't answer. Check that it's running, then try again.")}</p><div className="row-center"><button onClick={load}>{t("Try again")}</button></div></div>}
    {!error && !status && <p className="empty">{t("Checking…")}</p>}
    {status && <>
      {goodNews && <MacLetsGo />}
      {thanks && !goodNews && !held && !moved && !waiting?.overdue && <AddressConfirmed address={thanks.address} reprint={thanks.reprint} focus={Boolean(confirmed)} />}
      {held ? <MacHoldsBack access={status.lan_access} onChange={() => refresh(true)} /> : moved ? <AddressMoved address={status.address} onConfirmed={onConfirmed} /> : waiting?.overdue ? <AddressNotFound address={status.address} /> : <div className={`protection-hero ${level.tone}`} data-level={status.level}>
        <span className="protection-hero-icon"><Icon name={level.icon} /></span>
        <div>
          <h2>{protectionTitle(status)}</h2>
          {status.headline && <p className="lead">{tServer(status.headline, { total, covered })}</p>}
          {status.level !== "off" && dns && !dns.listening && <p className="subtle">{t("Home Radar's lookup service isn't running, so it can't protect anyone right now.")}</p>}
          {status.level !== "off" && dns?.listening && dns.answering === null && <p className="subtle">{t("Home Radar's lookup service is running. We haven't confirmed it answers yet; use the test below.")}</p>}
          {status.level === "protected" && <><p className="rescue-hint">{t("If the internet ever stops, this card says what to do.")}</p><div className="hero-actions"><RescueCardButton /></div></>}
          {["partial", "unprotected"].includes(status.level) && <div className="hero-actions"><button type="button" className="primary" onClick={goToSetup}>{t("Go to the setup steps")}</button></div>}
        </div>
      </div>}

      {choices.length > 1 && <AddressChoice choices={choices} onChosen={onChosen} />}

      <div className="panel selftest">
        <header><h2>{t("Test my protection")}</h2></header>
        <p className="subtle">{t("Home Radar asks for one normal website and one it should block, and checks it answers both correctly. It takes a few seconds.")}</p>
        <button className="primary" onClick={runTest} disabled={testing}>{testing ? t("Testing…") : t("Test my protection")}</button>
        <div className="selftest-live" role="status" aria-live="polite">
          {testing && <p className="subtle">{t("Running the test…")}</p>}
          {testError && <p className="selftest-error">{testError}</p>}
          <SelfTestResults result={test} />
        </div>
      </div>

      {added("status")}
    </>}

    {answered && <>
      <WebsiteCheck here simulated={simulated} devices={household} onNavigate={onNavigate} onSetUp={status ? goToSetup : undefined} onAllowed={() => setAllowances((count) => count + 1)} />
      {added("check")}
    </>}

    {status && <div className="panel protection-count">
      <header><h2>{t("{covered} of {devices} protected", { covered, devices: plural(total, "device") })}</h2></header>
      <div className="coverage-bar" role="progressbar" aria-label={t("Devices protected")} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}><span style={{ width: `${percent}%` }} /></div>
      {!devices.length ? <p className="subtle">{held ? t("No devices found yet. They'll appear here once your Mac lets Home Radar through.") : t("No devices found yet. Run a scan from the top of the page and they'll appear here.")}</p>
        : devices.length <= FEW_DEVICES ? <DeviceCoverageList devices={devices} />
        : <Fold as="h3" title={t("See all {count} devices", { count: devices.length })}><DeviceCoverageList devices={devices} /></Fold>}
    </div>}

    {answered && <>
      {added("broken")}

      <WhatToBlock onSetUp={status ? goToSetup : undefined} />
      {added("block")}

      <div className="panel protection-controls">
        <header><h2 id="always-allowed-title">{t("Always allowed websites")}</h2></header>
        <AllowedWebsites key={allowances} devices={household} />
      </div>
      {added("allowed")}
    </>}

    {status && <>
      {status.level === "protected"
        ? <details className="panel setup-collapsed"><summary>{t("Add more devices or review the setup steps")}</summary><DnsSetupGuide key={guideKey} headingLevel={3} onAddressChange={load} /></details>
        : <DnsSetupGuide key={guideKey} onAddressChange={load} notRunning={status.level === "off" || dns?.listening === false} heldBack={held} />}
      {added("setup")}
    </>}
  </section>;
}
