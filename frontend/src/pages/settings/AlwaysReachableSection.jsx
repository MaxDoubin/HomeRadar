import React, { useEffect, useRef, useState } from "react";
import { Notice } from "../../components/Notice";
import { Icon } from "../../icons";
import { getAlwaysReachable } from "../../lib/dnsApi";
import { getLanguage, t } from "../../lib/i18n";
import { SettingsGroup } from "./SettingsGroup";

export const ALWAYS_REACHABLE = "always-reachable"; // the section id other pages link to

const longDate = (day) => new Date(`${day}T12:00:00`).toLocaleDateString(getLanguage() === "es" ? "es-US" : undefined, { year: "numeric", month: "long", day: "numeric" });

const contactLine = (service) => (service.contact ? t(service.contact) : service.phone ? t("Call {phone}.", { phone: service.phone }) : "");

// The numbers that can be called: 988, 911, 211 and full ones. Numbers for texting have
// another shape (741741, 22522), so they never become a link that starts a call.
const VOICE_NUMBER = /(1-\d{3}-\d{3}-\d{4}|\b(?:988|911|211)\b)/;

// A sentence whose phone numbers can be tapped. A number said twice is a link once.
function Contact({ text, className }) {
  const parts = text.split(VOICE_NUMBER);
  return <span className={className}>{parts.map((part, index) => (index % 2 && parts.indexOf(part) === index
    ? <a key={index} className={part.length > 3 ? "call-link" : "call-link short"} href={`tel:${part.length > 3 ? `+${part.replaceAll("-", "")}` : part}`}>{part}</a>
    : part))}</span>;
}

// How to reach a service, in the reader's language first.
function HowToReach({ service, emergency }) {
  const contact = contactLine(service);
  if (!contact) return null;
  const spanish = service.spanish ? t(service.spanish) : "";
  const both = !!spanish && spanish === contact; // one sentence says it all for both languages
  if (getLanguage() !== "es") {
    return <>
      <Contact text={contact} className="contact" />
      {spanish && <span className={both ? undefined : "contact"}>{both ? t("They answer in Spanish too.") : <>{t("In Spanish:")} <Contact text={spanish} /></>}</span>}
    </>;
  }
  if (!spanish) {
    // Never beside 911: nobody should hesitate to call it because of their language.
    return <><Contact text={contact} className="contact" />{!emergency && <span className="subtle">{t("We could not confirm that they answer in Spanish.")}</span>}</>;
  }
  const same = both || (!service.contact && service.spanish.includes(service.phone));
  return <><Contact text={spanish} className="contact" />{!same && <span className="contact subtle">{t("In English:")} <Contact text={contact} /></span>}</>;
}

function StoppedNow({ service }) {
  const names = service.stopped_as_dangerous || [];
  if (!names.length) return null;
  const now = names.length === 1 ? t("{domain} is blocked right now.", { domain: names[0] }) : t("{domains} are blocked right now.", { domains: names.join(", ") });
  const instead = service.texts && service.phone ? t("Call or text instead.") : service.texts ? t("Text instead.") : service.phone ? t("Call instead.") : "";
  return <span className="always-reachable-stopped"><Icon name="warning" /><span>{now} {instead}</span></span>;
}

function Service({ service, emergency }) {
  return <li>
    <b>{t(service.name)}</b>
    {service.note && <span>{t(service.note)}</span>}
    <StoppedNow service={service} />
    <HowToReach service={service} emergency={emergency} />
    <small className="subtle">{service.domains.join(", ")}</small>
    {service.chat?.length > 0 && <small className="subtle">{t("Also needed by its chat: {domains}", { domains: service.chat.join(", ") })}</small>}
  </li>;
}

function StoppedNotice({ names, onNavigate }) {
  return <div className="always-reachable-action">
    <Notice tone="warn" text={names.length === 1
      ? t("This help site is blocked right now: {domain}. It is on the list of known malware and phishing sites. The phone numbers still work.", { domain: names[0] })
      : t("These help sites are blocked right now: {domains}. They are on the list of known malware and phishing sites. The phone numbers still work.", { domains: names.join(", ") })} />
    <p className="subtle">{t("If you are sure a site is safe, you can check it and allow it on the Protection page.")}</p>
    {onNavigate && <button type="button" onClick={() => onNavigate("Protection", "website-check")}>{t("Check a website")}</button>}
  </div>;
}

// The help that no pause, bedtime or block can stop (backend/dns/essential.py), shown
// openly with its limits. Read-only on purpose: nobody can switch help off for someone else.
export function AlwaysReachableSection({ onNavigate }) {
  const [list, setList] = useState(null);
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(true);
  const summary = useRef(null);
  const retry = useRef(null);
  const moveFocus = useRef(false);
  const load = () => {
    setLoading(true);
    getAlwaysReachable().then((result) => {
      if (!Array.isArray(result?.groups)) throw new Error("not a list");
      // The list takes the place of the button that was just pressed, so it gets the focus.
      moveFocus.current = !!retry.current && document.activeElement === retry.current;
      setList(result);
    }).catch(() => setFailed(true)).finally(() => setLoading(false));
  };
  useEffect(load, []);
  useEffect(() => {
    if (moveFocus.current) summary.current?.focus();
    moveFocus.current = false;
  }, [list]);
  const stopped = (list?.groups || []).flatMap((group) => group.services.flatMap((service) => service.stopped_as_dangerous || []));

  return <SettingsGroup id={ALWAYS_REACHABLE} title={t("Always reachable")} intro={t("Crisis lines, abuse and runaway help, poison control and Wi-Fi calling work on every device you haven't blocked, even when it is paused, in bedtime or filtered.")}>
    <div className="panel always-reachable">
      <p>{t("Someone in trouble must be able to reach help from their own phone. That is why this list is built in, and why nobody can remove an entry.")}</p>
      <p>{t("Home Radar never writes these visits down: not in Website lookups, not in alerts, not in the weekly email. For someone who is not safe at home, being seen looking for help can be the danger.")}</p>
      <p>{t("Tell everyone at home that this works. It only helps people who know about it.")}</p>
      {stopped.length > 0 && <StoppedNotice names={stopped} onNavigate={onNavigate} />}
      {!list && !failed && <p className="subtle" role="status">{t("Loading the list…")}</p>}
      {!list && failed && <div className="always-reachable-action">
        <Notice tone="warn" text={loading ? t("Loading the list…") : t("Couldn't load the list just now. The help on it still works.")} />
        {/* Stays in place and focusable while it works, so the keyboard never loses its spot. */}
        <button type="button" ref={retry} aria-disabled={loading || undefined} onClick={() => { if (!loading) load(); }}>{t("Try again")}</button>
      </div>}
      {list && <details className="always-reachable-list">
        <summary ref={summary}>{t("See the full list")}</summary>
        <p className="subtle">{t("These services are in the United States. We checked every entry by hand on {date}.", { date: longDate(list.checked) })}{getLanguage() !== "es" && <> {t("Where no Spanish option is shown, we could not confirm one.")}</>}</p>
        {list.groups.map((group) => <section key={group.id}>
          <h3>{t(group.label)}</h3>
          <ul>{group.services.map((service) => <Service key={service.name} service={service} emergency={group.id === "emergency"} />)}</ul>
        </section>)}
      </details>}
      <h3>{t("What this can't promise")}</h3>
      <ul className="plain-list">
        <li>{t("It may not cover every service or chat window. Some chats run on another company's system, which follows your normal rules. Calling or texting is the surest way.")}</li>
        <li>{t("A visit can still show in the browser's own history and at your internet provider. Parts of a help page that come from other companies are looked up and recorded as usual.")}</li>
        <li>{t("Mobile data works too: a phone with a mobile plan can reach help without your Wi-Fi.")}</li>
        <li>{t("A help site that lands on the list of known malware and phishing sites is blocked until it is safe again. If a help site won't open for any reason, call or text.")}</li>
        <li>{t("A device you blocked, or one still waiting for approval, can only use Wi-Fi calling, so a phone can still call 911.")}</li>
      </ul>
    </div>
  </SettingsGroup>;
}
