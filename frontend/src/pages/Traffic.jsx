import React from "react";
import { ActivityChart } from "../components/ActivityChart";
import { AllowButton } from "../components/WebsiteCheck";
import { formatNumber } from "../lib/clock";
import { t, tc } from "../lib/i18n";
import "../styles/shorter-menu.css";

export function Traffic({ traffic, devices, onNavigate, simulated = false }) {
  return <section>
    <div className="page-heading"><div><h1>{t("Website lookups")}</h1><p className="subtle">{t("Which websites your devices look up, and what Home Radar stopped.")}</p></div>
      {onNavigate && <button onClick={() => onNavigate("Protection", "website-check")}>{t("Check a website")}</button>}</div>
    <section className="summary compact two-facts" aria-label={t("Lookups summary")}>
      <div className="fact"><b>{formatNumber(traffic.lookups ?? traffic.queries)}</b><span>{t("lookups in the last 24 hours")}</span></div>
      <div className="fact"><b className="warn-text">{formatNumber(traffic.blocked)}</b><span>{t("blocked threats and trackers")}</span></div>
    </section>
    <div className="overview-columns traffic-columns">
      <article className="panel"><header><h2>{t("Requests by hour")}</h2></header><ActivityChart timeline={traffic.timeline} />{traffic.timeline?.length > 0 && <p className="legend"><span><i className="key" />{t("Requests")}</span><span><i className="key blocked" />{tc("requests", "Blocked")}</span></p>}</article>
      <article className="panel"><header><h2>{t("Most looked up")}</h2></header>
        <p className="subtle small-note">{t("Apps and ads look up sites on their own, too.")}</p>
        <ol className="ranking">{(traffic.top_domains || []).map((item) => <li key={item.domain} className={item.blocked > 0 ? "has-blocked" : undefined}><span className="ranking-name"><span className="mono">{item.domain}</span>{item.blocked > 0 && <small className="warn-text">{t("{n} blocked", { n: item.blocked })}</small>}</span>{item.blocked > 0 && <AllowButton domain={item.domain} devices={devices} onNavigate={onNavigate} simulated={simulated} />}<b>{item.count}</b></li>)}</ol>
        {!traffic.top_domains?.length && <p className="empty">{t("This fills in once devices use Home Radar for their internet lookups.")}</p>}
      </article>
    </div>
  </section>;
}
