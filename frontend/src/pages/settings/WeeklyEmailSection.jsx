import React, { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import { t } from "../../lib/i18n";
import { friendlyError } from "../../insights";
import { Notice } from "../../components/Notice";
import { EmailSettings } from "../../components/EmailSettings";
import { SettingsGroup } from "./SettingsGroup";
import { SaveStatus } from "./SaveStatus";
import { useSettingsForm } from "./useSettingsForm";

const KEYS = ["digest_email"];

export function WeeklyEmailSection({ settings, setSettings }) {
  const { draft, setField, save, busy: saving, message, fieldErrors, formError } = useSettingsForm(settings, setSettings, KEYS);
  const [digestPreview, setDigestPreview] = useState(null);
  const preview = useRef(null);
  // The button that opens the preview goes away, so focus moves on to the preview.
  useEffect(() => { if (digestPreview) preview.current?.focus(); }, [digestPreview]);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [digestBusy, setDigestBusy] = useState(false);
  const [digestNotice, setDigestNotice] = useState(null);
  const loadDigestPreview = async () => {
    setPreviewBusy(true);
    setDigestNotice(null);
    try {
      setDigestPreview(await api("/digest/preview"));
    } catch (err) {
      setDigestNotice({ tone: "warn", text: friendlyError(err.message), detail: err.message });
    } finally {
      setPreviewBusy(false);
    }
  };
  const sendDigest = async () => {
    setDigestBusy(true);
    setDigestNotice(null);
    try {
      await api("/digest/send", { method: "POST" });
      setDigestNotice({ tone: "good", text: t("Sent. Check your inbox.") });
    } catch (err) {
      setDigestNotice({ tone: "warn", text: friendlyError(err.message), detail: err.message });
    } finally {
      setDigestBusy(false);
    }
  };
  const submit = (event) => {
    event.preventDefault();
    save({ digest_email: draft.digest_email || "" }, { savedMessage: (saved) => (saved?.digest_email ? t("Saved. The weekly email will go to this address.") : t("Saved. The weekly email is turned off until you add an address.")) });
  };
  return <SettingsGroup id="email" title={t("Weekly email")} intro={t("A short summary of the week sent to one inbox: new devices, blocked threats, and one tip.")}>
    <div className="panel">
      <form className="settings-form" onSubmit={submit}>
        <label className="field"><span>{t("Send the summary to")}</span><input type="email" aria-invalid={!!fieldErrors.digest_email} aria-describedby={fieldErrors.digest_email ? "digest-email-error" : undefined} value={draft.digest_email || ""} onChange={(e) => setField("digest_email", e.target.value)} placeholder="family@example.com" />{fieldErrors.digest_email && <small id="digest-email-error" className="field-error">{fieldErrors.digest_email}</small>}</label>
        <div className="row-end"><SaveStatus formError={formError} message={message} /><button disabled={saving}>{saving ? t("Saving…") : t("Save email address")}</button></div>
      </form>
      <div className="setting-row">
        <div><b>{t("Security summary")}</b><p className="subtle">{t("See what this week's email would say, or send it right now.")}</p></div>
        <div className="button-pair">{!digestPreview && <button onClick={loadDigestPreview} disabled={previewBusy}>{previewBusy ? t("Loading…") : t("Preview")}</button>}<button onClick={sendDigest} disabled={digestBusy}>{digestBusy ? t("Sending…") : t("Send now")}</button></div>
      </div>
      <Notice {...(digestNotice || {})} />
      {digestPreview && <div className="email-preview" ref={preview} tabIndex={-1}><b>{digestPreview.subject}</b><pre>{digestPreview.body}</pre></div>}
    </div>
    <div className="panel"><EmailSettings recipient={settings?.digest_email || ""} /></div>
  </SettingsGroup>;
}
