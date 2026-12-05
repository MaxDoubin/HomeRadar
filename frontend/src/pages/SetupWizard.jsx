import React, { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { DeviceIcon } from "../icons";
import { Modal } from "../components/Modal";
import { DnsSetupGuide } from "../components/DnsSetupGuide";

export function SetupWizard({ onComplete }) {
  const [step, setStep] = useState(0);
  const [form, setForm] = useState({ household_name: "My Home", digest_email: "", dns_upstream: "1.1.1.1", notifications_enabled: true });
  const [busy, setBusy] = useState(false);
  const firstStep = useRef(true);
  // Move focus to the new step's heading so keyboard and screen-reader users land on it.
  useEffect(() => {
    if (firstStep.current) { firstStep.current = false; return; }
    document.getElementById("setup-title")?.focus();
  }, [step]);
  const finish = async () => {
    setBusy(true);
    try {
      await api("/setup", { method: "POST", body: JSON.stringify(form) });
      onComplete();
    } finally { setBusy(false); }
  };
  return <Modal as="section" className="setup" backdropClassName="setup-backdrop" labelledBy="setup-title" closeOnEscape={false} initialFocus="#setup-title">
    <div className="setup-top"><span className="brand-mark"><DeviceIcon name="radar" /></span><span>Home Radar</span><span className="step-count">Step {step + 1} of 3</span></div>
    {step === 0 && <><h1 id="setup-title" tabIndex={-1}>Turn this machine into your network lookout.</h1><p className="subtle">Home Radar finds every device on your network, blocks dangerous websites, and explains anything that needs your attention. Everything stays on this computer.</p><label className="field"><span>What should we call this household?</span><input value={form.household_name} onChange={(e) => setForm({ ...form, household_name: e.target.value })} /></label></>}
    {step === 1 && <><h1 id="setup-title" tabIndex={-1}>Choose safe network defaults.</h1><p className="subtle">Allowed requests go to this upstream DNS service. You'll test one device before changing anything on your router.</p><label className="field"><span>Upstream DNS</span><input value={form.dns_upstream} onChange={(e) => setForm({ ...form, dns_upstream: e.target.value })} /></label><label className="field"><span>Weekly summary email (optional)</span><input type="email" value={form.digest_email} onChange={(e) => setForm({ ...form, digest_email: e.target.value })} placeholder="family@example.com" /></label></>}
    {step === 2 && <><h1 id="setup-title" tabIndex={-1}>Start with visibility, then activate DNS.</h1><ol className="setup-checks"><li>Open the dashboard and run a scan.</li><li>Point one device at Home Radar for DNS and make sure it works.</li><li>Then update your router so every device uses it.</li></ol><details className="setup-dns-guide"><summary>Show me how to point devices at Home Radar</summary><DnsSetupGuide headingLevel={3} /></details><label className="toggle-row"><span><b>Browser notifications</b><small>Get a notification here when something needs you.</small></span><input type="checkbox" checked={form.notifications_enabled} onChange={(e) => setForm({ ...form, notifications_enabled: e.target.checked })} /></label></>}
    <footer>{step > 0 ? <button onClick={() => setStep(step - 1)}>Back</button> : <span />}{step < 2 ? <button className="primary" onClick={() => setStep(step + 1)} disabled={!form.household_name.trim()}>Continue</button> : <button className="primary" onClick={finish} disabled={busy}>{busy ? "Saving…" : "Open Home Radar"}</button>}</footer>
  </Modal>;
}
