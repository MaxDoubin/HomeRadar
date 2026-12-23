import React from "react";
import { ActivityChart } from "../components/ActivityChart";
import { AllowButton, WebsiteCheck } from "../components/WebsiteCheck";
import { t } from "../lib/i18n";

export function Traffic({ traffic, devices, onNavigate }) {
  const kilobytes = Math.round(((traffic.bytes_sent || 0) + (traffic.bytes_received || 0)) / 1024);
  return <section>
    <div className="page-heading"><div><h1>{t("Traffic")}</h1><p className="subtle">{t("Which websites your devices look up, and what Home Radar stopped.")}</p></div></div>
    <WebsiteCheck devices={devices} onNavigate={onNavigate} />
    <section className="summary compact" aria-label={t("Traffic summary")}>
      <div className="fact"><b>{traffic.lookups ?? traffic.queries ?? 0}</b><span>{t("lookups in the last 24 hours")}</span></div>
      <div className="fact"><b className="warn-text">{traffic.blocked || 0}</b><span>{t("blocked threats and trackers")}</span></div>
      <div className="fact"><b>{kilobytes} KB</b><span>{t("of traffic observed")}</span></div>
    </section>
    <div className="overview-columns">
      <article className="panel"><header><h2>{t("Requests by hour")}</h2></header><ActivityChart timeline={traffic.timeline} /><p className="legend"><span><i className="key" />{t("Requests")}</span><span><i className="key blocked" />{t("Blocked")}</span></p></article>
      <article className="panel"><header><h2>{t("Most visited")}</h2></header>
        <ol className="ranking">{(traffic.top_domains || []).map((item) => <li key={item.domain} className={item.blocked > 0 ? "has-blocked" : undefined}><span className="ranking-name"><span className="mono">{item.domain}</span>{item.blocked > 0 && <small className="warn-text">{t("{n} blocked", { n: item.blocked })}</small>}</span>{item.blocked > 0 && <AllowButton domain={item.domain} devices={devices} onNavigate={onNavigate} />}<b>{item.count}</b></li>)}</ol>
        {!traffic.top_domains?.length && <p className="empty">{t("This fills in once devices use Home Radar for their internet lookups.")}</p>}
      </article>
    </div>
  </section>;
}
