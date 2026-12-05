import React from "react";
import { InfoTip } from "../../components/InfoTip";
import { newRow } from "./customDns";

// Friendly editor for the names Home Radar answers itself: one row per name + IP address.
export function CustomDnsEditor({ rows, onChange, errors }) {
  const update = (id, key, value) => onChange(rows.map((row) => (row.id === id ? { ...row, [key]: value } : row)));
  const remove = (id) => onChange(rows.filter((row) => row.id !== id));
  return <fieldset className="dns-records">
    <legend>Names on your home network</legend>
    <p className="subtle">Give a device on your network an easy name, like <span className="mono">printer.lan</span>, and Home Radar will point it at that device's IP address <InfoTip term="ip" />.</p>
    {rows.length === 0 && <p className="subtle empty-note">No names yet.</p>}
    {rows.map((row, index) => {
      const rowErrors = errors[row.id] || {};
      return <div className="dns-row" key={row.id} role="group" aria-label={`Name ${index + 1}`}>
        <div className="field"><label htmlFor={`dns-name-${row.id}`}>Name</label><input id={`dns-name-${row.id}`} value={row.name} placeholder="printer.lan" autoCapitalize="off" autoCorrect="off" spellCheck={false} aria-invalid={!!rowErrors.name} aria-describedby={rowErrors.name ? `dns-name-error-${row.id}` : undefined} onChange={(e) => update(row.id, "name", e.target.value)} />{rowErrors.name && <small id={`dns-name-error-${row.id}`} className="field-error">{rowErrors.name}</small>}</div>
        <div className="field"><label htmlFor={`dns-ip-${row.id}`}>IP address</label><input id={`dns-ip-${row.id}`} value={row.ip} placeholder="192.168.1.20" inputMode="decimal" autoCapitalize="off" spellCheck={false} aria-invalid={!!rowErrors.ip} aria-describedby={rowErrors.ip ? `dns-ip-error-${row.id}` : undefined} onChange={(e) => update(row.id, "ip", e.target.value)} />{rowErrors.ip && <small id={`dns-ip-error-${row.id}`} className="field-error">{rowErrors.ip}</small>}</div>
        <button type="button" className="dns-remove" onClick={() => remove(row.id)} aria-label={`Remove name ${row.name || index + 1}`}>Remove</button>
      </div>;
    })}
    <button type="button" onClick={() => onChange([...rows, newRow()])}>Add a name</button>
  </fieldset>;
}
