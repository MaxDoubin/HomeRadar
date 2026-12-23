import React, { useCallback, useEffect, useRef, useState } from "react";
import { useChoiceSaves } from "../hooks/useChoiceSaves";
import { useListRefresh, withListStates } from "../hooks/useListRefresh";
import { categoryLabel, categoryList, choiceDevice, getPersonCategories, isBlocked, isBroad, PRESETS, saveError, setDeviceCategory, setPersonCategories } from "../lib/categories";
import { t } from "../lib/i18n";
import { CategoryPicker, listsMessage, LoadFailed, ProtectionOff, sameAsHome } from "./CategoryPicker";
import { Modal } from "./Modal";
import { Notice } from "./Notice";

const modesOf = (rows) => Object.fromEntries(rows.filter((row) => !row.always_on).map((row) => [row.id, row.mode]));
const presetModes = (preset, modes) => Object.fromEntries(Object.keys(modes).map((id) => [id, preset.blocks.includes(id) ? "on" : "inherit"]));
const differing = (wanted, modes) => Object.fromEntries(Object.entries(wanted).filter(([id, mode]) => modes[id] !== mode));

export function presetSummary(preset) {
  return preset.blocks.length
    ? t("Blocks {list}. Everything else is the same as home.", { list: categoryList(preset.blocks) })
    : t("Blocks nothing extra. Everything is the same as home.");
}

// "What to block" for one person: an age to start from, then each kind on its own. Every
// change saves at once on all their devices. onSaved gets the updated person, and onSetUp
// opens the Protection page.
export function PersonCategories({ person, onSaved, onClose, onSetUp }) {
  const [data, setData] = useState(null); // as saved; `pending` lies on top of it
  const [status, setStatus] = useState("loading");
  const [notes, setNotes] = useState({});
  const [errors, setErrors] = useState({});
  const [warned, setWarned] = useState([]);
  const [message, setMessage] = useState([]);
  const [problem, setProblem] = useState("");
  const [undo, setUndo] = useState(null); // what puts back the last age picked, from the server
  const [picked, setPicked] = useState("");
  const [working, setWorking] = useState(""); // the button whose request is running
  const { pending, submit, enqueue } = useChoiceSaves();
  const body = useRef(null);
  const turn = useRef(0); // counts actions, so a slow save never talks over a newer one
  const refocus = useRef(null);
  const name = person.name;

  const load = useCallback(async () => {
    const reply = await getPersonCategories(person.id);
    if (!Array.isArray(reply?.categories)) throw new Error("");
    setData(reply);
    return reply;
  }, [person.id]);
  const start = useCallback(() => load().then(() => setStatus("ready"), () => setStatus("error")), [load]);
  useEffect(() => { start(); }, [start]);

  // "Undo" and "Use Mia's choice" go away once they have worked. If the keyboard was on one,
  // it moves to the next sensible place instead of falling back to the top of the page.
  useEffect(() => {
    const find = refocus.current;
    refocus.current = null;
    find?.()?.focus();
  }, [undo, data]);
  // On a phone the answer to an age can land below the screen, with its warning and Undo.
  useEffect(() => { if (undo) body.current?.querySelector(".category-result")?.scrollIntoView?.({ block: "nearest" }); }, [undo]);
  const moveFocusFrom = (button, find) => { if (document.activeElement === button) refocus.current = find; };

  const rows = (data?.categories || []).map((row) => (row.id in pending ? { ...row, mode: pending[row.id] } : row));
  const modes = modesOf(rows);
  const clear = () => { turn.current += 1; setNotes({}); setMessage([]); setProblem(""); setUndo(null); };
  const save = (change) => submit(change.choices, async () => {
    const reply = await setPersonCategories(person.id, change);
    setData(reply);
    onSaved?.(reply.person);
    change.reply = reply;
  });

  const choose = async (row, mode) => {
    clear();
    setPicked("");
    setErrors((current) => ({ ...current, [row.id]: "" }));
    setWarned((current) => current.filter((id) => id !== row.id));
    const { final, error } = await save({ choices: { [row.id]: mode } });
    if (!final) return;
    if (error) { setErrors((current) => ({ ...current, [row.id]: saveError(error) })); return; }
    setNotes({ [row.id]: t("Saved.") });
    if (mode === "on" && isBroad(row.id)) setWarned((current) => [...current, row.id]);
  };
  const usePreset = async (preset) => {
    const label = t(PRESETS[preset.id]?.label || preset.id);
    const choices = differing(presetModes(preset, modes), modes);
    if (!Object.keys(choices).length) {
      // Nothing to save. An undo already on offer still belongs to the last change.
      setPicked(preset.id);
      setMessage([t("{name} already has the \"{preset}\" starting point.", { name, preset: label })]);
      return;
    }
    clear();
    setErrors({});
    setWarned([]);
    const change = { choices };
    const mine = turn.current;
    const { error } = await save(change);
    if (turn.current !== mine) return;
    if (error) { setProblem(saveError(error)); return; }
    setPicked(preset.id);
    setMessage([
      t("Saved. {name} now has the \"{preset}\" starting point.", { name, preset: label }),
      ...(choices.social === "on" ? [t("Social media is now blocked, so some message or school apps may stop working.")] : []),
    ]);
    setUndo(change.reply.undo);
  };
  const takeBack = async (event) => {
    if (working) return;
    const button = event.currentTarget;
    setWorking("undo");
    const { error } = await save({ ...undo });
    setWorking("");
    if (error) { setProblem(saveError(error)); return; }
    moveFocusFrom(button, () => body.current?.querySelector(".preset[aria-pressed='true']") || body.current?.querySelector(".preset"));
    setProblem("");
    setPicked("");
    setUndo(null);
    setMessage([t("Put back the way it was.")]);
  };
  const followPerson = async (event, choice, index) => {
    if (working) return;
    const button = event.currentTarget;
    clear();
    setWorking(`${choice.device_id}-${choice.category}`);
    await enqueue(async () => {
      try {
        await setDeviceCategory(choice.device_id, choice.category, "inherit");
        moveFocusFrom(button, () => {
          const left = body.current?.querySelectorAll(".category-exceptions button") || [];
          return left[Math.min(index, left.length - 1)] || body.current?.querySelector(".category-dialog-foot button");
        });
        try {
          const fresh = await load();
          onSaved?.(fresh.person);
        } catch { // saved, but the fresh picture did not arrive: take the line away ourselves
          setData((current) => ({ ...current, device_choices: current.device_choices.filter((item) => item !== choice) }));
        }
        setMessage([t("{device} now follows {name}'s choice.", { device: choiceDevice(choice) || t("One device"), name })]);
      } catch (err) {
        setProblem(saveError(err));
      }
    });
    setWorking("");
  };

  const titleId = `person-block-${person.id}`;
  const lists = listsMessage(rows, (row) => isBlocked(row));
  useListRefresh(Boolean(lists), () => getPersonCategories(person.id).then((reply) => setData((current) => withListStates(current, reply))).catch(() => {}));
  // With no choice made yet every age that blocks nothing would "match", so none is ticked
  // unless it was just picked.
  const untouched = Object.values(modes).every((mode) => mode === "inherit");
  const active = (preset) => !Object.keys(differing(presetModes(preset, modes), modes)).length && (!untouched || picked === preset.id);
  return <Modal labelledBy={titleId} className="category-dialog" backdropClassName="category-dialog-backdrop" onClose={onClose} closeOnBackdrop>
    <div ref={body}>
      <div className="category-dialog-head">
        <h2 id={titleId}>{t("What to block for {name}", { name })}</h2>
        <button type="button" className="icon-button" aria-label={t("Close")} data-modal-initial onClick={onClose}>×</button>
      </div>
      <p className="subtle">{t("Applies to all of {name}'s devices, now and when you add another. If you later choose something else for one device, that device keeps its own choice.", { name })}</p>
      {status === "loading" && <p className="subtle" role="status">{t("Loading…")}</p>}
      {status === "error" && <LoadFailed onRetry={() => { setStatus("loading"); start(); }} />}
      {status === "ready" && <>
        {data.protection_on === false && <ProtectionOff onSetUp={onSetUp} />}
        {(data.person?.device_ids || person.device_ids || []).length === 0 && <Notice text={t("{name} has no devices yet. Add them with Edit on the Family page, and these choices will apply to them.", { name })} />}
        <h3>{t("Start from an age")}</h3>
        <p className="subtle">{t("Only a starting point. Change anything below afterwards.")}</p>
        <div className="preset-row" role="group" aria-label={t("Start from an age")}>
          {(data.presets || []).map((preset) => <button type="button" key={preset.id} className="preset" aria-pressed={active(preset)} onClick={() => usePreset(preset)}>
            <b>{t(PRESETS[preset.id]?.label || preset.id)}</b>
            <small>{presetSummary(preset)}</small>
            {PRESETS[preset.id]?.role === person.role && <small className="preset-match">{t("Matches {name}'s profile", { name })}</small>}
          </button>)}
        </div>
        <div className="category-result">
          <div className="category-message" role="status">
            {message.map((text) => <p key={text}>{text}</p>)}
          </div>
          {problem && <p className="inline-error" role="alert">{problem}</p>}
          {undo && <button type="button" className="category-undo" aria-disabled={working ? "true" : undefined} onClick={takeBack}>{t("Undo")}</button>}
        </div>
        <h3>{t("Or choose one by one")}</h3>
        {lists && <p className="category-lists-note">{lists}</p>}
        <CategoryPicker rows={rows} idBase={`person-${person.id}-block`} followLabel={(row) => sameAsHome(row.household_enabled)} pending={pending} notes={notes} errors={errors} warned={warned} onDismissWarning={(id) => setWarned((current) => current.filter((item) => item !== id))} onChoose={choose} />
        {data.device_choices?.length > 0 && <>
          <h3>{t("Devices with their own choice")}</h3>
          <ul className="category-exceptions">
            {data.device_choices.map((choice, index) => {
              const vars = { device: choiceDevice(choice) || t("One device"), category: categoryLabel(choice.category) };
              return <li key={`${choice.device_id}-${choice.category}`}>
                <span>{choice.mode === "on" ? t("{device}: {category} is blocked", vars) : t("{device}: {category} is allowed", vars)}</span>
                <button type="button" aria-disabled={working ? "true" : undefined} onClick={(event) => followPerson(event, choice, index)} aria-label={t("Use {name}'s choice for {category} on {device}", { ...vars, name })}>{t("Use {name}'s choice", { name })}</button>
              </li>;
            })}
          </ul>
        </>}
      </>}
      <div className="category-dialog-foot"><button type="button" className="primary" onClick={onClose}>{t("Done")}</button></div>
    </div>
  </Modal>;
}
