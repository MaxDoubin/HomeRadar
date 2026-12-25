import React, { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { DeviceIcon } from "../icons";
import { Modal } from "../components/Modal";
import { getLanguage, t, useLanguage } from "../lib/i18n";
import { LanguagePicker } from "../components/LanguagePicker";
import { friendlyError } from "../lib/format";
import { DnsSetupGuide } from "../components/DnsSetupGuide";

// `macAsks`: Home Radar runs on a Mac, which asks the family before it may look for devices. The
// appliance says so; the browser may be on another computer.
export function SetupWizard({ onComplete, macAsks = false }) {
  // Subscribing here re-renders the whole wizard when the family picks a language in step 1.
  const [language] = useLanguage();
  const [step, setStep] = useState(0);
  const [form, setForm] = useState({ household_name: t("My Home"), digest_email: "", dns_upstream: "1.1.1.1", notifications_enabled: true });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const defaultName = useRef(t("My Home"));
  // Keep the suggested household name in the chosen language, unless the family already typed their own.
  useEffect(() => {
    const next = t("My Home");
    const previous = defaultName.current;
    defaultName.current = next;
    setForm((f) => (f.household_name === previous ? { ...f, household_name: next } : f));
  }, [language]);
  const firstStep = useRef(true);
  // Move focus to the new step's heading so keyboard and screen-reader users land on it.
  useEffect(() => {
    if (firstStep.current) { firstStep.current = false; return; }
    document.getElementById("setup-title")?.focus();
  }, [step]);
  const finish = async () => {
    setBusy(true);
    setError("");
    try {
      await api("/setup", { method: "POST", body: JSON.stringify({ ...form, digest_language: getLanguage() }) });
      onComplete();
    } catch (err) {
      setError(friendlyError(err));
    } finally { setBusy(false); }
  };
  return <Modal as="section" className="setup" backdropClassName="setup-backdrop" labelledBy="setup-title" closeOnEscape={false} initialFocus="#setup-title">
    <div className="setup-top"><span className="brand-mark"><DeviceIcon name="radar" /></span><span>Home Radar</span><span className="step-count">{t("Step {step} of 3", { step: step + 1 })}</span></div>
    {step === 0 && <><div className="setup-language"><LanguagePicker id="setup-language-picker" /><small className="setup-language-hint"><span lang="en">Prefer Spanish?</span> · <span lang="es">¿Prefieres español?</span></small></div><h1 id="setup-title" tabIndex={-1}>{t("Turn this machine into your network lookout.")}</h1><p className="subtle">{t("Home Radar finds the devices on your network, blocks dangerous websites on the ones that use it, and explains anything that needs your attention. Your history stays on this computer.")}</p>{macAsks && <p className="notice setup-mac" role="note">{t("If your Mac asks whether Home Radar may find devices on your network, choose Allow.")}</p>}<label className="field"><span>{t("What should we call this household?")}</span><input value={form.household_name} onChange={(e) => setForm({ ...form, household_name: e.target.value })} /></label></>}
    {step === 1 && <><h1 id="setup-title" tabIndex={-1}>{t("Two quick choices")}</h1><p className="subtle">{t("You can change both later in Settings.")}</p><label className="field"><span>{t("Internet address book (upstream DNS)")}</span><input value={form.dns_upstream} aria-describedby="setup-dns-hint" onChange={(e) => setForm({ ...form, dns_upstream: e.target.value })} /><small id="setup-dns-hint" className="subtle">{t("The service that finds websites for your devices. Most families can keep this.")}</small></label><label className="field"><span>{t("Weekly summary email (optional)")}</span><input type="email" value={form.digest_email} onChange={(e) => setForm({ ...form, digest_email: e.target.value })} placeholder={t("family@example.com")} /></label></>}
    {step === 2 && <><h1 id="setup-title" tabIndex={-1}>{t("See your devices first, then turn on protection.")}</h1><ol className="setup-checks"><li>{t("Open the dashboard and run a scan.")}</li><li>{t("Connect one phone or computer to Home Radar and check that websites still open.")}</li><li>{t("Then change one setting on your router, so nearly every device at home uses Home Radar.")}</li></ol><details className="setup-dns-guide"><summary>{t("Show me how to point devices at Home Radar")}</summary><DnsSetupGuide headingLevel={3} /></details><label className="toggle-row"><span><b>{t("Browser notifications")}</b><small>{t("Get a notification here when something needs you, while this page is open.")}</small></span><input type="checkbox" checked={form.notifications_enabled} onChange={(e) => setForm({ ...form, notifications_enabled: e.target.checked })} /></label></>}
    {error && <p className="inline-error" role="alert">{t("Home Radar couldn't save your choices. {error}", { error })}</p>}
    <footer>{step > 0 ? <button onClick={() => { setError(""); setStep(step - 1); }}>{t("Back")}</button> : <span />}{step < 2 ? <button className="primary" onClick={() => setStep(step + 1)} disabled={!form.household_name.trim()}>{t("Continue")}</button> : <button className="primary" onClick={finish} disabled={busy}>{busy ? t("Saving…") : t("Open Home Radar")}</button>}</footer>
  </Modal>;
}
