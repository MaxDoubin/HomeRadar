import React, { useCallback, useEffect, useRef, useState } from "react";
import { useChoiceSaves } from "../hooks/useChoiceSaves";
import { useListRefresh, withListStates } from "../hooks/useListRefresh";
import { categoryBlock, categoryLabel, getHomeCategories, isBroad, reasonFor, saveError, setHomeCategory, updateLists, wordList } from "../lib/categories";
import { isMissing } from "../lib/dnsApi";
import { localeFor } from "../lib/format";
import { t } from "../lib/i18n";
import { BroadWarning, CategoryRow, listsMessage, LoadFailed, ProtectionOff } from "./CategoryPicker";
import { Notice } from "./Notice";
import { useToast } from "./Toast";

const MAX_NAMES = 3;
const number = (value) => Number(value || 0).toLocaleString(localeFor());
const inUse = (row) => row.enabled || row.people_count > 0 || row.device_overrides_count > 0;

// "Blocked for Leo and Sofia": only the people whose own choice differs from the home's.
function peopleFact(row) {
  const names = (row.people || []).filter((person) => (person.mode === "on") !== Boolean(row.enabled)).map((person) => person.name);
  if (!names.length) return "";
  if (names.length > MAX_NAMES) return row.enabled ? t("Allowed for {count} people", { count: number(names.length) }) : t("Blocked for {count} people", { count: number(names.length) });
  return row.enabled ? t("Allowed for {names}", { names: wordList(names) }) : t("Blocked for {names}", { names: wordList(names) });
}

function facts(row) {
  const out = [peopleFact(row)];
  if (row.device_overrides_count === 1) out.push(t("1 device has its own choice"));
  else if (row.device_overrides_count > 1) out.push(t("{count} devices have their own choice", { count: number(row.device_overrides_count) }));
  if (row.blocked_24h === 1) out.push(t("1 blocked in the last 24 hours"));
  else if (row.blocked_24h > 1) out.push(t("{count} blocked in the last 24 hours", { count: number(row.blocked_24h) }));
  else if (inUse(row)) out.push(t("None blocked in the last 24 hours"));
  return out.filter(Boolean).join(" · ");
}

// The household switches on the Protection page. A change saves at once and goes back if
// it could not be saved. Hides itself on a Home Radar too old to have categories.
// onSetUp takes the reader to the setup steps further down the page.
export function WhatToBlock({ onSetUp }) {
  const toast = useToast();
  const [data, setData] = useState(null); // as saved; `pending` lies on top of it
  const [status, setStatus] = useState("loading");
  const [errors, setErrors] = useState({});
  const [warned, setWarned] = useState([]);
  const [updating, setUpdating] = useState(false);
  const [updateNote, setUpdateNote] = useState(null);
  const { pending, submit } = useChoiceSaves();
  const updateArea = useRef(null);
  const refocus = useRef(false);

  const load = useCallback(async () => {
    try {
      setData(await getHomeCategories());
      setStatus("ready");
    } catch (err) {
      setStatus(isMissing(err) ? "missing" : "error");
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const toggle = async (row) => {
    const next = !row.enabled;
    const name = categoryLabel(row.id, row.name);
    const drop = (current) => current.filter((id) => id !== row.id);
    setErrors((current) => ({ ...current, [row.id]: "" }));
    setWarned((current) => [...drop(current), ...(next && isBroad(row.id) ? [row.id] : [])]);
    const { final, error } = await submit({ [row.id]: next }, async () => {
      await setHomeCategory(row.id, next);
      setData((current) => ({ ...current, categories: current.categories.map((item) => (item.id === row.id ? { ...item, enabled: next } : item)) }));
    });
    if (!final) return;
    if (!error) {
      toast.success(next ? t("{category}: now blocked at home.", { category: name }) : t("{category}: no longer blocked at home.", { category: name }));
      return;
    }
    const text = saveError(error);
    setWarned(drop);
    setErrors((current) => ({ ...current, [row.id]: text }));
    toast.error(`${name}: ${text}`);
  };

  const rows = (data?.categories || []).map((row) => (row.id in pending ? { ...row, enabled: pending[row.id] } : row));
  const lists = listsMessage(rows, inUse);
  useListRefresh(Boolean(lists) && !updating, () => {
    if (updateArea.current?.contains(document.activeElement)) return; // the button must not vanish under the keyboard
    getHomeCategories().then((reply) => setData((current) => withListStates(current, reply))).catch(() => {});
  });

  // The button goes away when every list is here; the result line then takes its focus.
  useEffect(() => {
    if (!refocus.current || updating) return;
    refocus.current = false;
    if (!updateArea.current?.querySelector("button")) updateArea.current?.querySelector(".category-update-result")?.focus();
  }, [updating, lists]);

  const update = async (event) => {
    if (updating) return;
    const button = event.currentTarget;
    setUpdating(true);
    setUpdateNote(null);
    try {
      const outcome = await updateLists(rows);
      if (outcome === "ok") toast.success(t("The lists are up to date."));
      setUpdateNote({
        ok: { tone: "good", text: t("The lists are up to date.") },
        partly: { tone: "warn", text: t("Some lists couldn't be downloaded. Home Radar will try again by itself.") },
        failed: { tone: "warn", text: t("The lists couldn't be downloaded. Check your internet connection, then try again.") },
      }[outcome]);
      await getHomeCategories().then((reply) => setData((current) => withListStates(current, reply))).catch(() => {});
    } catch (err) {
      setUpdateNote({ tone: "warn", text: reasonFor(err) || t("Something went wrong. Please try again.") });
    } finally {
      refocus.current = document.activeElement === button;
      setUpdating(false);
    }
  };

  if (status === "missing") return null;
  return <section className="panel what-to-block" aria-labelledby="what-to-block-title">
    <header><h2 id="what-to-block-title">{t("What to block")}</h2></header>
    <p className="subtle">{t("Choose the kinds of websites to block for everyone at home. On the Family page you can choose for one person, and in a device's rules for one device.")}</p>
    {status === "loading" && <p className="subtle" role="status">{t("Loading…")}</p>}
    {status === "error" && <LoadFailed onRetry={() => { setStatus("loading"); load(); }} />}
    {status === "ready" && <>
      {data.protection_on === false && <ProtectionOff onSetUp={onSetUp} />}
      {(lists || updating || updateNote) && <div className="category-update" ref={updateArea}>
        {lists && !updating && <p className="category-lists-note">{lists}</p>}
        {updating && <p className="subtle" role="status">{t("Downloading the lists. This can take a minute.")}</p>}
        {(lists || updating) && <div className="category-update-action">
          <button type="button" onClick={update} aria-disabled={updating ? "true" : undefined}>{updating ? t("Updating…") : t("Update lists")}</button>
          {!updating && <p className="subtle">{t("Downloads public lists from the internet. Nothing about your home is sent.")}</p>}
        </div>}
        {updateNote && <div className="category-update-result" tabIndex={-1}><Notice tone={updateNote.tone} text={updateNote.text} /></div>}
      </div>}
      <ul className="category-list">
        {rows.map((row) => <CategoryRow key={row.id} row={row} idBase="home-block" error={errors[row.id]}
          control={<button type="button" role="switch" className="switch" aria-checked={Boolean(row.enabled)} aria-label={categoryBlock(row.id, row.name)} aria-describedby={`home-block-${row.id}-about`} aria-busy={row.id in pending || undefined} onClick={() => toggle(row)}>
            <span className="switch-track" aria-hidden="true"><span className="switch-thumb" /></span>
            <span className="switch-word" aria-hidden="true">{row.enabled ? t("Blocked") : t("Allowed")}</span>
          </button>}>
          {facts(row) && <small className="category-facts">{facts(row)}</small>}
          {row.enabled && warned.includes(row.id) && <BroadWarning onDismiss={() => setWarned((current) => current.filter((id) => id !== row.id))}>
            {t("Some apps other people at home use may stop working too. If that happens, turn this off, or choose Allow for just one person or device.")}
          </BroadWarning>}
        </CategoryRow>)}
      </ul>
    </>}
  </section>;
}
