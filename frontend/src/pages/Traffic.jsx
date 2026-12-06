import React from "react";
import { ActivityChart } from "../components/ActivityChart";
import { AllowButton, WebsiteCheck } from "../components/WebsiteCheck";
import { t } from "../lib/i18n";

export function Traffic({ traffic }) {
  const kilobytes = Math.round(((traffic.bytes_sent || 0) + (traffic.bytes_received || 0)) / 1024);
  return <section>
    <div className="page-heading"><div><h1>Traffic</h1><p className="subtle">Which websites your devices look up, and what Home Radar stopped.</p></div></div>
    <WebsiteCheck />
    <section className="summary compact" aria-label="Traffic summary">
      <div className="fact"><b>{traffic.queries || 0}</b><span>lookups in the last 24 hours</span></div>
      <div className="fact"><b className="warn-text">{traffic.blocked || 0}</b><span>blocked threats and trackers</span></div>
      <div className="fact"><b>{kilobytes} KB</b><span>of traffic observed</span></div>
    </section>
    <div className="overview-columns">
      <article className="panel"><header><h2>Requests by hour</h2></header><ActivityChart timeline={traffic.timeline} /><p className="legend"><span><i className="key" />Requests</span><span><i className="key blocked" />Blocked</span></p></article>
      <article className="panel"><header><h2>Most visited</h2></header>
        <ol className="ranking">{(traffic.top_domains || []).map((item) => <li key={item.domain} className={item.blocked > 0 ? "has-blocked" : undefined}><span className="ranking-name"><span className="mono">{item.domain}</span>{item.blocked > 0 && <small className="warn-text">{t("{n} blocked", { n: item.blocked })}</small>}</span>{item.blocked > 0 && <AllowButton domain={item.domain} />}<b>{item.count}</b></li>)}</ol>
        {!traffic.top_domains?.length && <p className="empty">This fills in once devices use Home Radar for their internet lookups.</p>}
      </article>
    </div>
  </section>;
}
