import React, { useState } from "react";
import { api } from "../../api";
import { friendlyError } from "../../insights";
import { Notice } from "../../components/Notice";

export function WeeklyEmailSection() {
  const [digestPreview, setDigestPreview] = useState(null);
  const [digestBusy, setDigestBusy] = useState(false);
  const [digestNotice, setDigestNotice] = useState(null);
  const loadDigestPreview = async () => {
    try {
      setDigestPreview(await api("/digest/preview"));
    } catch (err) {
      setDigestNotice({ tone: "warn", text: friendlyError(err.message), detail: err.message });
    }
  };
  const sendDigest = async () => {
    setDigestBusy(true);
    setDigestNotice(null);
    try {
      await api("/digest/send", { method: "POST" });
      setDigestNotice({ tone: "good", text: "Sent. Check your inbox." });
    } catch (err) {
      setDigestNotice({ tone: "warn", text: friendlyError(err.message), detail: err.message });
    } finally {
      setDigestBusy(false);
    }
  };
  return <div className="settings-group">
    <h2>Weekly summary email</h2>
    <div className="panel">
      <div className="setting-row">
        <div><b>Security summary</b><p className="subtle">A short weekly email: new devices, blocked threats, and one tip.</p></div>
        <div className="button-pair">{!digestPreview && <button onClick={loadDigestPreview}>Preview</button>}<button onClick={sendDigest} disabled={digestBusy}>{digestBusy ? "Sending…" : "Send now"}</button></div>
      </div>
      <Notice {...(digestNotice || {})} />
      {digestPreview && <div className="email-preview"><b>{digestPreview.subject}</b><pre>{digestPreview.body}</pre></div>}
    </div>
  </div>;
}
