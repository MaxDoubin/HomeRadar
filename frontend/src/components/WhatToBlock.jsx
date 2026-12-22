import React, { useCallback, useEffect, useRef, useState } from "react";
import { categoryLabel, getHomeCategories, isBroad, setHomeCategory, updateLists } from "../lib/categories";
import { isMissing } from "../lib/dnsApi";
import { friendlyError } from "../lib/format";
import { getLanguage, t } from "../lib/i18n";
import { BroadWarning, CategoryRow } from "./CategoryPicker";
import { Notice } from "./Notice";
import { useToast } from "./Toast";

const number = (value) => Number(value || 0).toLocaleString(getLanguage() === "es" ? "es-US" : undefined);
const inUse = (row) => row.enabled || row.people_count > 0 || row.device_overrides_count > 0;

function facts(row) {
  const out = [];
  if (row.blocked_24h === 1) out.push(t("1 blocked in the last 24 hours"));
  else if (row.blocked_24h > 1) out.push(t("{count} blocked in the last 24 hours", { count: number(row.blocked_24h) }));
  else if (inUse(row)) out.push(t("None blocked in the last 24 hours"));
  if (row.device_overrides_count === 1) out.push(t("1 device has its own choice"));
  else if (row.device_overrides_count > 1) out.push(t("{count} devices have their own choice", { count: number(row.device_overrides_count) }));
  if (row.people_count === 1) out.push(t("1 person has their own choice"));
  else if (row.people_count > 1) out.push(t("{count} people have their own choice", { count: number(row.people_count) }));
  return out.join(" · ");
}

function listNote(row) {
  if (row.list_state === "not_downloaded" || (!row.list_state && !row.domain_count)) return t("The list hasn't been downloaded yet, so nothing of this kind can be blocked right now.");
  if (row.list_state === "starter" && inUse(row)) return t("Only the best-known sites for now. The full list hasn't been downloaded yet.");
  return "";
}

// The household switches on the Protection page. A change saves at once and goes back if
// it could not be saved. Hides itself on a Home Radar too old to have categories.
export function WhatToBlock() {
  const toast = useToast();
  const [data, setData] = useState(null);
  const [status, setStatus] = useState("loading");
  const [errors, setErrors] = useState({});
  const [warned, setWarned] = useState([]);
  const [updating, setUpdating] = useState(false);
  const [updateNote, setUpdateNote] = useState(null);
  const saving = useRef(new Set());
  const queue = useRef(Promise.resolve());

  const load = useCallback(async () => {
    try {
      setData(await getHomeCategories());
      setStatus("ready");
    } catch (err) {
      setStatus(isMissing(err) ? "missing" : "error");
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const setEnabled = (id, enabled) => setData((current) => ({ ...current, categories: current.categories.map((row) => (row.id === id ? { ...row, enabled } : row)) }));
  const toggle = (row) => {
    if (saving.current.has(row.id)) return;
    const next = !row.enabled;
    const name = categoryLabel(row.id, row.name);
    saving.current.add(row.id);
    setEnabled(row.id, next);
    setErrors((current) => ({ ...current, [row.id]: "" }));
    setWarned((current) => [...current.filter((id) => id !== row.id), ...(next && isBroad(row.id) ? [row.id] : [])]);
    // One save at a time: the home's switches are stored together.
    queue.current = queue.current.then(async () => {
      try {
        await setHomeCategory(row.id, next);
        toast.success(next ? t("{category}: now blocked at home.", { category: name }) : t("{category}: no longer blocked at home.", { category: name }));
      } catch (err) {
        const text = t("Couldn't save that, so nothing changed. {reason}", { reason: friendlyError(err) });
        setEnabled(row.id, !next);
        setWarned((current) => current.filter((id) => id !== row.id));
        setErrors((current) => ({ ...current, [row.id]: text }));
        toast.error(`${name}: ${text}`);
      } finally {
        saving.current.delete(row.id);
      }
    });
  };

  const rows = data?.categories || [];
  const update = async () => {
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
      await load();
    } catch (err) {
      setUpdateNote({ tone: "warn", text: friendlyError(err) });
    } finally {
      setUpdating(false);
    }
  };

  if (status === "missing") return null;
  const needsLists = rows.some((row) => listNote(row));
  return <section className="panel what-to-block" aria-labelledby="what-to-block-title">
    <header><h2 id="what-to-block-title">{t("What to block")}</h2></header>
    <p className="subtle">{t("Choose the kinds of websites to block for everyone at home. On the Family page you can choose for one person, and in a device's rules for one device.")}</p>
    {status === "loading" && <p className="subtle" role="status">{t("Loading…")}</p>}
    {status === "error" && <div className="category-failed"><Notice tone="warn" text={t("Couldn't load what is being blocked.")} /><button type="button" onClick={() => { setStatus("loading"); load(); }}>{t("Try again")}</button></div>}
    {status === "ready" && <>
      {data.protection_on === false && <Notice tone="warn" text={t("Protection isn't running, so nothing is blocked right now. Your choices are saved and start working as soon as protection is on.")} />}
      <ul className="category-list">
        {rows.map((row) => <CategoryRow key={row.id} row={row} idBase="home-block" error={errors[row.id]}
          control={<button type="button" role="switch" className="switch" aria-checked={Boolean(row.enabled)} aria-labelledby={`home-block-${row.id}-name`} aria-describedby={`home-block-${row.id}-about`} onClick={() => toggle(row)}>
            <span className="switch-track" aria-hidden="true"><span className="switch-thumb" /></span>
            <span className="switch-word" aria-hidden="true">{row.enabled ? t("Blocked") : t("Allowed")}</span>
          </button>}>
          {facts(row) && <small className="category-facts">{facts(row)}</small>}
          {listNote(row) && <small className="category-list-note">{listNote(row)}</small>}
          {row.enabled && warned.includes(row.id) && <BroadWarning onDismiss={() => setWarned((current) => current.filter((id) => id !== row.id))}>
            {t("Some apps other people at home use may stop working too. If that happens, turn this off, or choose Allow for just one person or device.")}
          </BroadWarning>}
        </CategoryRow>)}
      </ul>
      {(needsLists || updating || updateNote) && <div className="category-update">
        {(needsLists || updating) && <button type="button" onClick={update} disabled={updating}>{updating ? t("Updating…") : t("Update lists")}</button>}
        {updating && <p className="subtle" role="status">{t("Downloading the lists. This can take a minute.")}</p>}
        {!updating && !updateNote && <p className="subtle">{t("Downloads public lists from the internet. Nothing about your home is sent.")}</p>}
        {updateNote && <Notice tone={updateNote.tone} text={updateNote.text} />}
      </div>}
    </>}
  </section>;
}
