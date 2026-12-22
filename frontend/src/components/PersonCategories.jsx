import React, { useCallback, useEffect, useState } from "react";
import { categoryLabel, categoryList, getPersonCategories, isBroad, PRESETS, setDeviceCategory, setPersonCategories } from "../lib/categories";
import { friendlyError } from "../lib/format";
import { t } from "../lib/i18n";
import { CategoryPicker, sameAsHome } from "./CategoryPicker";
import { Modal } from "./Modal";
import { Notice } from "./Notice";

const modesOf = (data) => Object.fromEntries(data.categories.filter((row) => !row.always_on).map((row) => [row.id, row.mode]));
const presetModes = (preset, modes) => Object.fromEntries(Object.keys(modes).map((id) => [id, preset.blocks.includes(id) ? "on" : "inherit"]));
const differing = (wanted, modes) => Object.fromEntries(Object.entries(wanted).filter(([id, mode]) => modes[id] !== mode));

export function presetSummary(preset) {
  return preset.blocks.length
    ? t("Blocks {list}. Everything else is the same as home.", { list: categoryList(preset.blocks) })
    : t("Blocks nothing extra. Everything is the same as home.");
}

// "What to block" for one person: an age to start from, then each kind on its own. Every
// change saves at once on all their devices. onSaved gets the updated person.
export function PersonCategories({ person, onSaved, onClose }) {
  const [data, setData] = useState(null);
  const [status, setStatus] = useState("loading");
  const [busy, setBusy] = useState(false);
  const [notes, setNotes] = useState({});
  const [errors, setErrors] = useState({});
  const [warned, setWarned] = useState([]);
  const [message, setMessage] = useState("");
  const [problem, setProblem] = useState("");
  const [undo, setUndo] = useState(null);
  const name = person.name;

  const load = useCallback(async () => {
    try {
      const reply = await getPersonCategories(person.id);
      if (!Array.isArray(reply?.categories)) throw new Error("");
      setData(reply);
      setStatus("ready");
    } catch {
      setStatus("error");
    }
  }, [person.id]);
  useEffect(() => { load(); }, [load]);

  // Saves some choices; returns an error sentence, or "" when it worked.
  const save = async (choices) => {
    setBusy(true);
    setNotes({}); setErrors({}); setMessage(""); setProblem(""); setUndo(null);
    const before = data;
    setData({ ...data, categories: data.categories.map((row) => (row.id in choices ? { ...row, mode: choices[row.id] } : row)) });
    try {
      const saved = await setPersonCategories(person.id, choices);
      setData(saved);
      setWarned(Object.keys(choices).filter((id) => choices[id] === "on" && isBroad(id)));
      onSaved?.(saved.person);
      return "";
    } catch (err) {
      setData(before);
      return t("Couldn't save that, so nothing changed. {reason}", { reason: friendlyError(err) });
    } finally {
      setBusy(false);
    }
  };
  const choose = async (row, mode) => {
    if (busy) return;
    const failed = await save({ [row.id]: mode });
    if (failed) setErrors({ [row.id]: failed }); else setNotes({ [row.id]: t("Saved.") });
  };
  const usePreset = async (preset) => {
    if (busy) return;
    const modes = modesOf(data);
    const changes = differing(presetModes(preset, modes), modes);
    if (!Object.keys(changes).length) return;
    const failed = await save(changes);
    if (failed) { setProblem(failed); return; }
    setMessage(t("Saved. {name} now has the \"{preset}\" starting point.", { name, preset: t(PRESETS[preset.id]?.label || preset.id) }));
    setUndo(Object.fromEntries(Object.keys(changes).map((id) => [id, modes[id]])));
  };
  const takeBack = async () => {
    const failed = await save(undo);
    if (failed) setProblem(failed); else setMessage(t("Put back the way it was."));
  };
  const followPerson = async (choice) => {
    if (busy) return;
    setBusy(true); setProblem(""); setMessage("");
    try {
      await setDeviceCategory(choice.device_id, choice.category, "inherit");
      setMessage(t("{device} now follows {name}'s choice.", { device: choice.device_name || t("One device"), name }));
      await load();
    } catch (err) {
      setProblem(t("Couldn't save that, so nothing changed. {reason}", { reason: friendlyError(err) }));
    } finally {
      setBusy(false);
    }
  };

  const titleId = `person-block-${person.id}`;
  const modes = data ? modesOf(data) : {};
  const matches = (preset) => !Object.keys(differing(presetModes(preset, modes), modes)).length;
  return <Modal labelledBy={titleId} className="category-dialog" backdropClassName="category-dialog-backdrop" onClose={onClose} closeOnBackdrop>
    <div className="category-dialog-head">
      <h2 id={titleId}>{t("What to block for {name}", { name })}</h2>
      <button type="button" className="icon-button" aria-label={t("Close")} data-modal-initial onClick={onClose}>×</button>
    </div>
    <p className="subtle">{t("Applies to all of {name}'s devices, now and when you add another. If you later choose something else for one device, that device keeps its own choice.", { name })}</p>
    {status === "loading" && <p className="subtle" role="status">{t("Loading…")}</p>}
    {status === "error" && <div className="category-failed"><Notice tone="warn" text={t("Couldn't load what is being blocked.")} /><button type="button" onClick={() => { setStatus("loading"); load(); }}>{t("Try again")}</button></div>}
    {status === "ready" && <>
      {data.protection_on === false && <Notice tone="warn" text={t("Protection isn't running, so nothing is blocked right now. Your choices are saved and start working as soon as protection is on.")} />}
      {(data.person?.device_ids || person.device_ids || []).length === 0 && <Notice text={t("{name} has no devices yet. Add them with Edit on the Family page, and these choices will apply to them.", { name })} />}
      <h3>{t("Start from an age")}</h3>
      <p className="subtle">{t("Only a starting point. Change anything below afterwards.")}</p>
      <div className="preset-row" role="group" aria-label={t("Start from an age")}>
        {(data.presets || []).map((preset) => <button type="button" key={preset.id} className="preset" aria-pressed={matches(preset)} onClick={() => usePreset(preset)}>
          <b>{t(PRESETS[preset.id]?.label || preset.id)}</b><small>{presetSummary(preset)}</small>
        </button>)}
      </div>
      <div className="category-message" role="status">
        {message && <p>{message}</p>}
      </div>
      {undo && <button type="button" className="category-undo" disabled={busy} onClick={takeBack}>{t("Undo")}</button>}
      {problem && <p className="inline-error" role="alert">{problem}</p>}
      <h3>{t("Or choose one by one")}</h3>
      <CategoryPicker rows={data.categories} idBase={`person-${person.id}-block`} followLabel={(row) => sameAsHome(row.household_enabled)} busy={busy} notes={notes} errors={errors} warned={warned} onDismissWarning={(id) => setWarned((current) => current.filter((item) => item !== id))} onChoose={choose} />
      {data.device_choices?.length > 0 && <>
        <h3>{t("Devices with their own choice")}</h3>
        <ul className="category-exceptions">
          {data.device_choices.map((choice) => {
            const vars = { device: choice.device_name || t("One device"), category: categoryLabel(choice.category) };
            return <li key={`${choice.device_id}-${choice.category}`}>
              <span>{choice.mode === "on" ? t("{device}: {category} is blocked", vars) : t("{device}: {category} is allowed", vars)}</span>
              <button type="button" disabled={busy} onClick={() => followPerson(choice)} aria-label={t("Use {name}'s choice for {category} on {device}", { ...vars, name })}>{t("Use {name}'s choice", { name })}</button>
            </li>;
          })}
        </ul>
      </>}
    </>}
    <div className="category-dialog-foot"><button type="button" className="primary" onClick={onClose}>{t("Done")}</button></div>
  </Modal>;
}
