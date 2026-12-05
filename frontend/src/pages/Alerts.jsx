import React from "react";
import { Icon } from "../icons";
import { severityInfo } from "../lib/status";
import { AlertGuide, SimulatedTag } from "../components/AlertGuide";

export function Alerts({ alerts, onResolve, onAlertAction, freshAlertIds = new Set() }) {
  return <section>
    <div className="page-heading"><div><h1>Alerts</h1><p className="subtle">Every alert explained in plain English, with a one-tap fix.</p></div></div>
    <div className="alert-list">
      {alerts.map((alert) => {
        const severity = severityInfo(alert.severity);
        return <article className={`alert-card ${severity.tone}${freshAlertIds.has(alert.id) ? " alert-new" : ""}`} key={alert.id}>
          <i className={`sev ${severity.tone}`} aria-hidden="true" />
          <div className="alert-body">
            <p className="alert-meta"><span className={`${severity.tone}-text`}>{severity.label}</span><SimulatedTag alert={alert} /><time dateTime={alert.created_at}>{new Date(alert.created_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</time></p>
            <h3>{alert.title}</h3>
            <AlertGuide alert={alert} onAct={onAlertAction} />
            <details className="alert-detail"><summary>Technical details</summary><p>{alert.description}</p></details>
          </div>
          <button className="resolve" onClick={() => onResolve(alert.id)}>Resolve</button>
        </article>;
      })}
      {!alerts.length && <div className="panel empty-state"><Icon name="shield" /><h2>All clear</h2><p className="subtle">No open alerts. Home Radar will let you know if anything changes.</p></div>}
    </div>
  </section>;
}
