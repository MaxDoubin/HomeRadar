import React from "react";
import { Icon } from "../../icons";
import { t } from "../../lib/i18n";

export function PeopleEmpty({ onAdd }) {
  return <div className="panel empty-state family-empty">
    <Icon name="family" />
    <h2>{t("No one here yet")}</h2>
    <p className="subtle">{t("Add the people in your home so you can pause their internet or set a bedtime for all their devices at once.")}</p>
    <button className="primary" data-add-person onClick={onAdd}>{t("Add a person")}</button>
    <ol className="family-steps">
      <li><b>{t("Add a person")}</b><span className="subtle">{t("A name and a picture are enough to start.")}</span></li>
      <li><b>{t("Pick their devices")}</b><span className="subtle">{t("Their phone, tablet, laptop or game console.")}</span></li>
      <li><b>{t("Pause or set a bedtime")}</b><span className="subtle">{t("One tap covers everything that belongs to them.")}</span></li>
    </ol>
  </div>;
}
