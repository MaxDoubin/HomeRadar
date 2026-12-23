import React from "react";
import { wasUpdated } from "../../lib/checkList";
import { t } from "../../lib/i18n";

// Where things went when the menu became shorter, for people who knew the old one.
const PLACES = [
  { from: "Live view", now: "Devices, tab “Live map”", page: "Live" },
  { from: "Privacy", now: "Protection, tab “Privacy”", page: "Privacy" },
  { from: "Traffic", now: "What happened, tab “Website lookups”", page: "Traffic" },
  { from: "Check a website", now: "Protection, “Check a website”", page: "Protection", section: "website-check" },
  { from: "Always allowed websites", now: "Protection, “Always allowed websites”", page: "Protection", section: "always-allowed" },
];

function Task({ done, onNavigate }) {
  return <>
    <p>{t("The menu is shorter now, with 8 entries instead of 11. These things have a new place:")}</p>
    <ul className="moved-list">
      {PLACES.map((place) => <li key={place.from}>
        <b>{t(place.from)}</b>
        <button type="button" className="text-button" onClick={() => onNavigate(place.page, place.section)}>{t(place.now)}</button>
      </li>)}
    </ul>
    <p className="subtle small-note moved-more">{t("On a phone, Protection and What happened are under More.")}</p>
    <p className="subtle small-note">{t("On Home, the weekly cards are under “This week and in total”. In Settings, the parts for experts are under “Advanced”.")}</p>
    <div className="row-start"><button type="button" className="primary" onClick={done}>{t("Got it")}</button></div>
  </>;
}

export default { id: "what-moved", order: 0, live: () => (wasUpdated("2.0") ? {} : null), Task };
