import React from "react";
import { categoryAbout, categoryLabel, isBroad } from "../lib/categories";
import { t } from "../lib/i18n";

// One kind of website: name, one sentence, extra facts, and the control on the right.
// `note` and `error` say what the last change did; both are announced.
export function CategoryRow({ row, idBase, control, children, note = "", error = "" }) {
  return <li className="category-row" data-category={row.id}>
    <div className="category-text">
      <b id={`${idBase}-${row.id}-name`}>{categoryLabel(row.id, row.name)}</b>
      <small id={`${idBase}-${row.id}-about`}>{categoryAbout(row.id, row.description)}</small>
    </div>
    <div className="category-control">{row.always_on ? <span className="coverage-pill good">{t("Always on")}</span> : control}</div>
    <div className="category-extra">{children}</div>
    <p className="category-note" role="status">{note}</p>
    {error && <p className="category-note inline-error" role="alert">{error}</p>}
  </li>;
}

export function BroadWarning({ children, onDismiss }) {
  return <div className="category-warning" role="status">
    <p>{children}</p>
    <button type="button" className="text-button" onClick={onDismiss}>{t("OK, got it")}</button>
  </div>;
}

// The three-way choice used for a person and for one device. `followLabel(row)` words the
// first option ("Same as home (blocked)"); `warned` lists the broad kinds just turned on.
export function CategoryPicker({ rows, idBase, followLabel, busy, notes, errors, warned = [], onDismissWarning, onChoose }) {
  return <ul className="category-list">
    {rows.map((row) => <CategoryRow key={row.id} row={row} idBase={idBase} note={notes[row.id]} error={errors[row.id]}
      control={<select value={row.mode} aria-labelledby={`${idBase}-${row.id}-name`} aria-describedby={`${idBase}-${row.id}-about`} aria-busy={busy || undefined} onChange={(event) => onChoose(row, event.target.value)}>
        <option value="inherit">{followLabel(row)}</option>
        <option value="on">{t("Block")}</option>
        <option value="off">{t("Allow")}</option>
      </select>}>
      {isBroad(row.id) && row.mode === "on" && warned.includes(row.id) && <BroadWarning onDismiss={() => onDismissWarning(row.id)}>
        {t("Some apps may stop working, even ones used for messages or school. If that happens, come back and choose Allow.")}
      </BroadWarning>}
    </CategoryRow>)}
  </ul>;
}

// "Same as home (blocked)", from the choice that applies when nothing else was chosen.
export const sameAsHome = (blocked) => (blocked ? t("Same as home (blocked)") : t("Same as home (allowed)"));
