import React, { useCallback, useEffect, useRef, useState } from "react";
import { AddressMoved } from "../components/AddressMoved";
import { DnsSetupGuide } from "../components/DnsSetupGuide";
import { RescueCardButton } from "../components/RescueCard";
import { Icon } from "../icons";
import { plural } from "../insights";
import { addressMoved, getProtectionStatus, runProtectionSelfTest } from "../lib/protectionApi";
import { t } from "../lib/i18n";
import { tServer } from "../lib/serverText";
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

export function DeviceCoverageList({ devices }) {
  const sorted = [...devices].sort((a, b) => (COVERAGE[a.coverage]?.order ?? 1) - (COVERAGE[b.coverage]?.order ?? 1));
  return <ul className="coverage-list">{sorted.map((device) => {
    const info = COVERAGE[device.coverage] || COVERAGE.unknown;
    return <li key={device.device_id}>
      <span><strong>{device.name}</strong><small>{device.ip}{device.ip ? " · " : ""}{device.last_query_at ? t("last website lookup {when}", { when: timeAgo(device.last_query_at) }) : t("no website lookups seen yet")}</small></span>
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

export function Protection() {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState("");
  const [testing, setTesting] = useState(false);
  const [test, setTest] = useState(null);
  const [testError, setTestError] = useState("");
  const [confirmed, setConfirmed] = useState("");
  const confirmedNote = useRef(null);
  useEffect(() => { if (confirmed) confirmedNote.current?.focus(); }, [confirmed]);
  const load = useCallback(() => {
    setError("");
    return getProtectionStatus().then(setStatus).catch((err) => { setStatus(null); setError(err.message || "error"); });
  }, []);
  useEffect(() => { load(); }, [load]);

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

  // The notice with the button goes away, so focus moves to the line that says it worked.
  const onConfirmed = async (address) => { await load(); setConfirmed(address.address); };

  const level = LEVELS[status?.level] || LEVELS.off;
  const devices = status?.devices || [];
  const total = status?.total_devices ?? devices.length;
  const covered = status?.protected_devices ?? 0;
  const percent = total ? Math.round((covered / total) * 100) : 0;
  const dns = status?.dns;
  const moved = addressMoved(status);
  // A new address means new setup steps, so the guide loads them again.
  const guideKey = `${status?.address?.address}:${status?.address?.expected}`;

  return <section className="protection-page" data-testid="protection-page">
    <div className="page-heading">
      <div><h1>{t("Am I protected?")}</h1><p className="subtle">{t("Home Radar blocks ads, trackers and dangerous sites for devices that use it for website lookups.")}</p></div>
    </div>
    {error && <div className="panel empty-state"><Icon name="shield" /><h2>{t("Couldn't check your protection")}</h2><p className="subtle">{t("Home Radar didn't answer. Check that it's running, then try again.")}</p><div className="row-center"><button onClick={load}>{t("Try again")}</button></div></div>}
    {!error && !status && <p className="empty">{t("Checking…")}</p>}
    {status && <>
      {confirmed && !moved && <p className="notice good address-steady" role="status" ref={confirmedNote} tabIndex={-1}><Icon name="check" /><span>{t("Thank you. Home Radar now expects your devices at {address}. To stop this from happening again, see “Keep this address” below.", { address: confirmed })}</span></p>}
      {moved ? <AddressMoved address={status.address} onConfirmed={onConfirmed} /> : <div className={`protection-hero ${level.tone}`} data-level={status.level}>
        <span className="protection-hero-icon"><Icon name={level.icon} /></span>
        <div>
          <h2>{t(level.title)}</h2>
          {status.headline && <p className="lead">{tServer(status.headline, { total, covered })}</p>}
          {status.level !== "off" && dns && !dns.listening && <p className="subtle">{t("Home Radar's lookup service isn't running, so it can't protect anyone right now.")}</p>}
          {status.level !== "off" && dns?.listening && dns.answering === null && <p className="subtle">{t("Home Radar's lookup service is running. We haven't confirmed it answers yet; use the test below.")}</p>}
          {status.level === "protected" && <div className="hero-actions"><RescueCardButton /></div>}
        </div>
      </div>}

      <div className="panel protection-count">
        <header><h2>{t("{covered} of {devices} protected", { covered, devices: plural(total, "device") })}</h2></header>
        <div className="coverage-bar" role="progressbar" aria-label={t("Devices protected")} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}><span style={{ width: `${percent}%` }} /></div>
        {devices.length
          ? <DeviceCoverageList devices={devices} />
          : <p className="subtle">{t("No devices found yet. Run a scan from the top of the page and they'll appear here.")}</p>}
      </div>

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

      {status.level === "protected"
        ? <details className="panel setup-collapsed"><summary>{t("Add more devices or review the setup steps")}</summary><DnsSetupGuide key={guideKey} headingLevel={3} onAddressChange={load} /></details>
        : <DnsSetupGuide key={guideKey} onAddressChange={load} />}
    </>}
  </section>;
}
