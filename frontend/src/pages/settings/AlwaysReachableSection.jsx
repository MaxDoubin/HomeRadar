import React, { useEffect, useState } from "react";
import { Notice } from "../../components/Notice";
import { getAlwaysReachable } from "../../lib/dnsApi";
import { getLanguage, t } from "../../lib/i18n";
import { SettingsGroup } from "./SettingsGroup";

export const ALWAYS_REACHABLE = "always-reachable"; // the section id other pages link to

const longDate = (day) => new Date(`${day}T12:00:00`).toLocaleDateString(getLanguage() === "es" ? "es-US" : undefined, { year: "numeric", month: "long", day: "numeric" });

const contactLine = (service) => (service.contact ? t(service.contact) : service.phone ? t("Call {phone}.", { phone: service.phone }) : "");

function Service({ service }) {
  const contact = contactLine(service);
  return <li>
    <b>{t(service.name)}</b>
    {contact && <span>{contact}</span>}
    {service.spanish && <span>{t("In Spanish:")} {t(service.spanish)}</span>}
    <small className="subtle">{service.domains.join(", ")}</small>
  </li>;
}

// The help that no pause, bedtime or block can stop (backend/dns/essential.py), shown
// openly with its limits. Read-only on purpose: nobody can switch help off for someone else.
export function AlwaysReachableSection() {
  const [list, setList] = useState(null);
  const [failed, setFailed] = useState(false);
  const load = () => {
    setFailed(false);
    getAlwaysReachable().then((result) => (Array.isArray(result?.groups) ? setList(result) : setFailed(true))).catch(() => setFailed(true));
  };
  useEffect(load, []);
  const stopped = (list?.groups || []).flatMap((group) => group.services.flatMap((service) => service.stopped_as_dangerous || []));

  return <SettingsGroup id={ALWAYS_REACHABLE} title={t("Always reachable")} intro={t("Crisis lines, abuse and runaway help, poison control and Wi-Fi calling work on every approved device, even when it is paused, in bedtime or filtered.")}>
    <div className="panel always-reachable">
      <p>{t("Someone in trouble must be able to reach help from their own phone. That is why this list is built in, and why nobody can remove an entry.")}</p>
      <p>{t("Home Radar never writes these visits down: not in Traffic, not in alerts, not in the weekly email. For someone who is not safe at home, being seen looking for help can be the danger.")}</p>
      <p>{t("Tell everyone at home that this works. It only helps people who know about it.")}</p>
      {stopped.length > 0 && <Notice tone="warn" text={t("Blocked right now because it is on the list of known malware and phishing sites: {domains}. The phone numbers still work. If you are sure the website is safe, you can allow it with Check a website on the Traffic page.", { domains: stopped.join(", ") })} />}
      {failed && <div className="always-reachable-error"><Notice tone="warn" text={t("Couldn't load the list just now. The help on it still works.")} /><button type="button" onClick={load}>{t("Try again")}</button></div>}
      {!list && !failed && <p className="subtle" role="status">{t("Loading the list…")}</p>}
      {list && <details className="always-reachable-list">
        <summary>{t("See the full list")}</summary>
        <p className="subtle">{t("These services are in the United States. We checked every entry by hand on {date}.", { date: longDate(list.checked) })} {t("Where no Spanish option is shown, we could not confirm one.")}</p>
        {list.groups.map((group) => <section key={group.id}>
          <h3>{t(group.label)}</h3>
          <ul>{group.services.map((service) => <Service key={service.name} service={service} />)}</ul>
        </section>)}
      </details>}
      <h3>{t("What this can't promise")}</h3>
      <ul className="plain-list">
        <li>{t("It may not cover every service or chat window. Some chats run on another company's system, which follows your normal rules. Calling or texting is the surest way.")}</li>
        <li>{t("A visit can still show in the browser's own history and at your internet provider. Parts of a help page that come from other companies are looked up and recorded as usual.")}</li>
        <li>{t("Mobile data works too: a phone with a mobile plan can reach help without your Wi-Fi.")}</li>
        <li>{t("A help site that lands on the list of known malware and phishing sites is blocked until it is safe again.")}</li>
        <li>{t("A device you blocked, or one still waiting for approval, can only use Wi-Fi calling, so a phone can still call 911.")}</li>
      </ul>
    </div>
  </SettingsGroup>;
}
