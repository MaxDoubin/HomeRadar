import React, { useEffect, useState } from "react";
import { t } from "../../lib/i18n";
import { InfoTip } from "../../components/InfoTip";
import { CustomDnsEditor } from "./CustomDnsEditor";
import { parseRecords, validateRows } from "./customDns";
import { SaveStatus } from "./SaveStatus";
import { useSettingsForm } from "./useSettingsForm";

const KEYS = ["dns_upstream", "custom_dns_records"];
const PRESETS = [
  { value: "1.1.1.1", label: "Cloudflare (1.1.1.1)" },
  { value: "8.8.8.8", label: "Google (8.8.8.8)" },
  { value: "9.9.9.9", label: "Quad9 (9.9.9.9), blocks known bad sites" }, // label translated where shown
];

// "Internet address book (upstream DNS)" plus the household's own names, saved together.
export function DnsSettings({ settings, setSettings }) {
  const { draft, setField, save, busy, message, fieldErrors, formError } = useSettingsForm(settings, setSettings, KEYS);
  const [rows, setRows] = useState([]);
  const [rowErrors, setRowErrors] = useState({});
  const [custom, setCustom] = useState(false);
  useEffect(() => {
    if (!settings) return;
    setRows(parseRecords(settings.custom_dns_records));
    setCustom(!PRESETS.some((item) => item.value === settings.dns_upstream));
  }, [settings?.dns_upstream, settings?.custom_dns_records]);
  // The appliance names the entry it refused, so show its answer beside that name.
  const refused = fieldErrors.custom_dns_records;
  const [unplaced, setUnplaced] = useState("");
  useEffect(() => {
    const row = refused && rows.find((item) => item.name.trim() && refused.toLowerCase().startsWith(`${item.name.trim().toLowerCase().replace(/\.$/, "")} `));
    if (row) setRowErrors({ [row.id]: { name: refused } });
    setUnplaced(row ? "" : refused || "");
  }, [refused]);
  const upstream = draft.dns_upstream || "";
  const preset = custom ? "custom" : upstream;
  const choosePreset = (value) => {
    setCustom(value === "custom");
    if (value !== "custom") setField("dns_upstream", value);
  };
  const changeRows = (next) => { setRows(next); setRowErrors({}); };
  const submit = (event) => {
    event.preventDefault();
    const { errors, json } = validateRows(rows);
    setRowErrors(errors);
    if (Object.keys(errors).length) return;
    save({ dns_upstream: upstream, custom_dns_records: json }, { savedMessage: t("Saved. DNS changes apply within a minute.") });
  };
  const clientError = Object.keys(rowErrors).length ? t("Fix the highlighted names, then save again.") : "";
  return <form className="panel settings-form dns-form" onSubmit={submit}>
    <div className="field">
      <span><span id="upstream-label">{t("Internet address book (upstream DNS)")}</span> <InfoTip term="upstream_dns" /> <InfoTip term="dns" /></span>
      <p className="subtle">{t("When a device visits a website, Home Radar looks up its address using this outside service. Most families can keep the default.")}</p>
      <select aria-labelledby="upstream-label" value={preset} onChange={(e) => choosePreset(e.target.value)}>
        {PRESETS.map((item) => <option key={item.value} value={item.value}>{t(item.label)}</option>)}
        <option value="custom">{t("Something else…")}</option>
      </select>
      {preset === "custom" && <label className="field"><span>{t("IP addresses of the service, separated by commas")}</span><input value={upstream} placeholder="1.1.1.1, 9.9.9.9" aria-invalid={!!fieldErrors.dns_upstream} aria-describedby={fieldErrors.dns_upstream ? "dns-upstream-error" : undefined} onChange={(e) => setField("dns_upstream", e.target.value)} /></label>}
      {fieldErrors.dns_upstream && <small id="dns-upstream-error" className="field-error">{fieldErrors.dns_upstream}</small>}
    </div>
    <CustomDnsEditor rows={rows} onChange={changeRows} errors={rowErrors} />
    {unplaced && <small className="field-error">{unplaced}</small>}
    <div className="row-end"><SaveStatus formError={clientError || formError} message={message} /><button className="primary" disabled={busy}>{busy ? t("Saving…") : t("Save DNS settings")}</button></div>
  </form>;
}
