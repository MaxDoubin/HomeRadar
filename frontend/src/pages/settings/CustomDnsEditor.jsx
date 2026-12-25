import React from "react";
import { InfoTip } from "../../components/InfoTip";
import { t } from "../../lib/i18n";
import { newRow } from "./customDns";

// Friendly editor for the names Home Radar answers itself: one row per name + IP address.
export function CustomDnsEditor({ rows, onChange, errors }) {
  const update = (id, key, value) => onChange(rows.map((row) => (row.id === id ? { ...row, [key]: value } : row)));
  const remove = (id) => onChange(rows.filter((row) => row.id !== id));
  // One translated sentence with the example name marked, so the example can be styled.
  const intro = t("Give a device on your network an easy name, like {example}, and Home Radar will point it at that device's IP address.", { example: "\u0001" }).split("\u0001");
  return <fieldset className="dns-records">
    <legend>{t("Names on your home network")}</legend>
    <p className="subtle">{intro[0]}<span className="mono">printer.lan</span>{intro[1]} <InfoTip term="ip" /></p>
    {rows.length === 0 && <p className="subtle empty-note">{t("No names yet.")}</p>}
    {rows.map((row, index) => {
      const rowErrors = errors[row.id] || {};
      return <div className="dns-row" key={row.id} role="group" aria-label={t("Name {number}", { number: index + 1 })}>
        <div className="field"><label htmlFor={`dns-name-${row.id}`}>{t("Name")}</label><input id={`dns-name-${row.id}`} value={row.name} placeholder="printer.lan" autoCapitalize="off" autoCorrect="off" spellCheck={false} aria-invalid={!!rowErrors.name} aria-describedby={rowErrors.name ? `dns-name-error-${row.id}` : undefined} onChange={(e) => update(row.id, "name", e.target.value)} />{rowErrors.name && <small id={`dns-name-error-${row.id}`} className="field-error">{rowErrors.name}</small>}</div>
        <div className="field"><label htmlFor={`dns-ip-${row.id}`}>{t("IP address")}</label><input id={`dns-ip-${row.id}`} value={row.ip} placeholder="192.168.1.20" inputMode="decimal" autoCapitalize="off" spellCheck={false} aria-invalid={!!rowErrors.ip} aria-describedby={rowErrors.ip ? `dns-ip-error-${row.id}` : undefined} onChange={(e) => update(row.id, "ip", e.target.value)} />{rowErrors.ip && <small id={`dns-ip-error-${row.id}`} className="field-error">{rowErrors.ip}</small>}</div>
        <button type="button" className="dns-remove" onClick={() => remove(row.id)} aria-label={t("Remove name {name}", { name: row.name || index + 1 })}>{t("Remove")}</button>
      </div>;
    })}
    <button type="button" onClick={() => onChange([...rows, newRow()])}>{t("Add a name")}</button>
  </fieldset>;
}
