import React, { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import { getLanguage, LANGUAGES, t } from "../../lib/i18n";
import { rawMessage } from "../../lib/format";
import { friendlyError } from "../../insights";
import { Notice } from "../../components/Notice";
import { EmailSettings, sendProblem } from "../../components/EmailSettings";
import { SettingsGroup } from "./SettingsGroup";
import { SaveStatus } from "./SaveStatus";
import { useSettingsForm } from "./useSettingsForm";

const KEYS = ["digest_email", "digest_language"];
const SERVER_DEFAULT = "en"; // what the email is written in until somebody chooses

export function WeeklyEmailSection({ settings, setSettings }) {
  const { draft, setField, save, busy: saving, message, fieldErrors, formError } = useSettingsForm(settings, setSettings, KEYS);
  const [digestPreview, setDigestPreview] = useState(null);
  const preview = useRef(null);
  // The button that opens the preview goes away, so focus moves on to the preview.
  useEffect(() => { if (digestPreview) preview.current?.focus(); }, [digestPreview]);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [digestBusy, setDigestBusy] = useState(false);
  const [digestNotice, setDigestNotice] = useState(null);
  const current = settings?.digest_language || SERVER_DEFAULT;
  // A family setting this up for the first time is offered the language it is reading.
  const language = draft.digest_language || (settings?.digest_email ? current : getLanguage());
  const inLanguage = (path, code = language) => (code === current ? path : `${path}?language=${code}`);
  const loadDigestPreview = async (code) => {
    setPreviewBusy(true);
    setDigestNotice(null);
    try {
      setDigestPreview(await api(inLanguage("/digest/preview", code)));
    } catch (err) {
      setDigestNotice({ tone: "warn", text: friendlyError(rawMessage(err)), detail: err.message });
    } finally {
      setPreviewBusy(false);
    }
  };
  const chooseLanguage = (code) => {
    setField("digest_language", code);
    if (digestPreview) loadDigestPreview(code);
  };
  const sendDigest = async () => {
    setDigestBusy(true);
    setDigestNotice(null);
    try {
      await api(inLanguage("/digest/send"), { method: "POST" });
      setDigestNotice({ tone: "good", text: t("Sent. Check your inbox.") });
    } catch (err) {
      setDigestNotice({ tone: "warn", text: sendProblem(rawMessage(err)) || friendlyError(rawMessage(err)), detail: err.message });
    } finally {
      setDigestBusy(false);
    }
  };
  const submit = (event) => {
    event.preventDefault();
    save({ digest_email: draft.digest_email || "", ...(language !== current && { digest_language: language }) }, { savedMessage: (saved) => (saved?.digest_email ? t("Saved. The weekly email will go to this address.") : t("Saved. The weekly email is turned off until you add an address.")) });
  };
  return <SettingsGroup id="email" title={t("Messages")} intro={t("What Home Radar sends you, and where to.")}>
    <div className="panel">
      <header><h3>{t("Weekly email")}</h3></header>
      <p className="subtle">{t("A short summary of the week sent to one inbox: your score, new devices, alerts and what was blocked.")}</p>
      <form className="settings-form" onSubmit={submit}>
        <label className="field"><span>{t("Send the summary to")}</span><input type="email" aria-invalid={!!fieldErrors.digest_email} aria-describedby={fieldErrors.digest_email ? "digest-email-error" : undefined} value={draft.digest_email || ""} onChange={(e) => setField("digest_email", e.target.value)} placeholder="family@example.com" />{fieldErrors.digest_email && <small id="digest-email-error" className="field-error">{fieldErrors.digest_email}</small>}</label>
        <label className="field"><span>{t("Language of the email")}</span><select value={language} onChange={(e) => chooseLanguage(e.target.value)}>{LANGUAGES.map(({ code, label }) => <option key={code} value={code} lang={code}>{label}</option>)}</select></label>
        <div className="row-end"><SaveStatus formError={formError} message={message} /><button disabled={saving}>{saving ? t("Saving…") : t("Save address and language")}</button></div>
      </form>
      <div className="setting-row">
        <div><b>{t("Security summary")}</b><p className="subtle">{t("See what this week's email would say, or send it right now.")}</p></div>
        <div className="button-pair">{!digestPreview && <button onClick={() => loadDigestPreview(language)} disabled={previewBusy}>{previewBusy ? t("Loading…") : t("Preview")}</button>}<button onClick={sendDigest} disabled={digestBusy}>{digestBusy ? t("Sending…") : t("Send now")}</button></div>
      </div>
      <Notice {...(digestNotice || {})} />
      {digestPreview && <div className="email-preview" ref={preview} tabIndex={-1} lang={digestPreview.language || SERVER_DEFAULT}><b>{digestPreview.subject}</b><pre>{digestPreview.body}</pre></div>}
    </div>
    <div className="panel"><EmailSettings recipient={settings?.digest_email || ""} /></div>
  </SettingsGroup>;
}
