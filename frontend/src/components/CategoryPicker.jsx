import React from "react";
import { categoryAbout, categoryLabel, isBroad } from "../lib/categories";
import { t } from "../lib/i18n";
import { Notice } from "./Notice";

const nothingToBlockWith = (row) => row.list_state === "not_downloaded";

// One kind of website: name, one sentence, extra facts, and the control on the right.
// `note` and `error` say what the last change did; both are announced.
export function CategoryRow({ row, idBase, control, children, note = "", error = "" }) {
  const fixed = nothingToBlockWith(row)
    ? <span className="coverage-pill warn">{t("Waiting for its list")}</span>
    : <span className="coverage-pill good">{t("Always blocked")}</span>;
  return <li className="category-row" data-category={row.id}>
    <div className="category-text">
      <b id={`${idBase}-${row.id}-name`}>{categoryLabel(row.id, row.name)}</b>
      <small id={`${idBase}-${row.id}-about`}>{categoryAbout(row.id, row.description)}</small>
    </div>
    <div className="category-control">{row.always_on ? fixed : control}</div>
    <div className="category-extra">
      {children}
      {nothingToBlockWith(row) && <small className="category-list-note">{t("The list hasn't been downloaded yet, so nothing of this kind can be blocked right now.")}</small>}
    </div>
    <p className="category-note" role="status">{note}</p>
    {error && <p className="category-note inline-error" role="alert">{error}</p>}
  </li>;
}

// Said once for the whole list: which of the kinds blocked here still miss their full list.
export function listsMessage(rows, blocked) {
  if (rows.some((row) => row.list_state === "starter" && blocked(row))) return t("Some full lists haven't been downloaded yet, so only the best-known sites are blocked for now. Home Radar downloads them by itself, usually within a few minutes.");
  if (rows.some(nothingToBlockWith)) return t("One list hasn't been downloaded yet. Home Radar downloads it by itself, usually within a few minutes.");
  return "";
}

export function BroadWarning({ children, onDismiss }) {
  // The button is about to disappear: hand the focus to the choice it belongs to.
  const dismiss = (event) => {
    event.currentTarget.closest("[data-category]")?.querySelector(".category-control button, .category-control select")?.focus();
    onDismiss();
  };
  return <div className="category-warning" role="status">
    <p>{children}</p>
    <button type="button" className="text-button" onClick={dismiss}>{t("OK, got it")}</button>
  </div>;
}

export function ProtectionOff({ onSetUp }) {
  return <div className="category-off">
    <Notice tone="warn" text={t("Protection isn't running, so nothing is blocked right now. Your choices are saved and start working as soon as protection is on.")} />
    {onSetUp && <button type="button" onClick={onSetUp}>{t("Set up protection")}</button>}
  </div>;
}

export function LoadFailed({ onRetry }) {
  const retry = (event) => {
    const heading = event.currentTarget.closest("section, [role='dialog']")?.querySelector("h2, h3, h4");
    if (heading) { heading.tabIndex = -1; heading.focus(); }
    onRetry();
  };
  return <div className="category-failed">
    <Notice tone="warn" text={t("Couldn't load what is being blocked.")} />
    <button type="button" onClick={retry}>{t("Try again")}</button>
  </div>;
}

// The three-way choice used for a person and for one device. `followLabel(row)` words the
// first option ("Same as home (blocked)"); `warned` lists the broad kinds just turned on.
export function CategoryPicker({ rows, idBase, followLabel, pending, notes, errors, warned = [], onDismissWarning, onChoose }) {
  return <ul className="category-list">
    {rows.map((row) => <CategoryRow key={row.id} row={row} idBase={idBase} note={notes[row.id]} error={errors[row.id]}
      control={<select value={row.mode} aria-labelledby={`${idBase}-${row.id}-name`} aria-describedby={`${idBase}-${row.id}-about`} aria-busy={row.id in pending || undefined} onChange={(event) => onChoose(row, event.target.value)}>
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
