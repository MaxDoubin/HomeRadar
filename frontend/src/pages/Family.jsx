import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { PersonCategories } from "../components/PersonCategories";
import { Slot } from "../components/Slot";
import { friendlyError } from "../lib/format";
import { t } from "../lib/i18n";
import { PeopleEmpty } from "./family/PeopleEmpty";
import { PersonCard } from "./family/PersonCard";
import { blankDraft, draftFrom, PersonForm, SCHEDULE_KEYS } from "./family/PersonForm";
import { ALWAYS_REACHABLE } from "./settings/AlwaysReachableSection";

export { blockedLine, differsLine, PAUSE_OPTIONS, pauseLabel, ROLES } from "./family/PersonCard";

// Said where pausing happens: help keeps working. The list itself lives in Settings.
function HelpLine({ onNavigate }) {
  return <p className="family-help subtle">
    <span>{t("Crisis lines and Wi-Fi calling keep working during a pause or bedtime.")}</span>
    {onNavigate && <button type="button" className="link-button" onClick={() => onNavigate("Settings", ALWAYS_REACHABLE)}>{t("See what is always reachable")}</button>}
  </p>;
}

export function Family({ onNavigate }) {
  const [people, setPeople] = useState([]);
  const [devices, setDevices] = useState([]);
  const [status, setStatus] = useState("loading");
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState("");
  const [pageError, setPageError] = useState("");
  const [blocking, setBlocking] = useState(null);

  const page = useRef(null);
  // Closing the form or removing someone takes the focused control away with it: go to that
  // person's Edit button, else to "Add a person".
  const formOpen = draft !== null;
  const wasOpen = useRef(false);
  const lastPerson = useRef(null);
  useEffect(() => {
    if (formOpen) lastPerson.current = draft.id;
    else if (wasOpen.current) (page.current?.querySelector(`[data-edit-person="${lastPerson.current}"]`) || page.current?.querySelector("[data-add-person]"))?.focus();
    wasOpen.current = formOpen;
  }, [formOpen, draft?.id]);

  const load = useCallback(async () => {
    try {
      const [peopleList, deviceList] = await Promise.all([api("/people"), api("/devices").catch(() => [])]);
      setPeople(Array.isArray(peopleList) ? peopleList : []);
      setDevices(Array.isArray(deviceList) ? deviceList : deviceList?.devices || []);
      setStatus("ready");
    } catch {
      setStatus("error");
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const replacePerson = (updated) => setPeople((list) => list.map((person) => (person.id === updated.id ? updated : person)));

  const act = async (work) => {
    setBusy(true);
    setPageError("");
    try {
      await work();
    } catch (err) {
      setPageError(friendlyError(err));
    } finally {
      setBusy(false);
    }
  };

  const pause = (person, duration) => act(async () => replacePerson(await api(`/people/${person.id}/pause`, { method: "POST", body: JSON.stringify({ duration }) })));
  const resume = (person) => act(async () => replacePerson(await api(`/people/${person.id}/pause`, { method: "DELETE" })));
  const remove = (person) => act(async () => {
    await api(`/people/${person.id}`, { method: "DELETE" });
    setPeople((list) => list.filter((entry) => entry.id !== person.id));
    page.current?.querySelector("h1")?.focus();
  });

  const save = async () => {
    const name = draft.name.trim();
    if (!name) { setFormError(t("Enter a name.")); return; }
    for (const prefix of ["school", "weekend"]) {
      if (Boolean(draft[`${prefix}_start`]) !== Boolean(draft[`${prefix}_end`])) {
        setFormError(t("Set both a bedtime and a wake-up time, or leave both empty."));
        return;
      }
    }
    setBusy(true);
    setFormError("");
    try {
      const body = JSON.stringify({ name, emoji: draft.emoji || null, role: draft.role });
      const saved = draft.id
        ? await api(`/people/${draft.id}`, { method: "PATCH", body })
        : await api("/people", { method: "POST", body });
      // From here the person exists, so a later failure must not create a duplicate on retry.
      setDraft((current) => (current ? { ...current, id: saved.id } : current));
      await api(`/people/${saved.id}/devices`, { method: "PUT", body: JSON.stringify({ device_ids: draft.device_ids }) });
      const schedule = Object.fromEntries(SCHEDULE_KEYS.map((key) => [key, draft[key] || null]));
      await api(`/people/${saved.id}/schedule`, { method: "PUT", body: JSON.stringify(schedule) });
      setDraft(null);
      await load();
    } catch (err) {
      setFormError(friendlyError(err));
      load();
    } finally {
      setBusy(false);
    }
  };

  const startEdit = (person) => { setFormError(""); setDraft(person ? draftFrom(person) : blankDraft()); };

  return <section className="family-page" ref={page}>
    <div className="page-heading">
      <div><h1 tabIndex={-1}>{t("Family")}</h1><p className="subtle">{t("Group devices by person, pause someone's internet in one tap and set bedtimes.")}</p></div>
      {status === "ready" && !draft && people.length > 0 && <button className="primary" data-add-person onClick={() => startEdit(null)}>{t("Add a person")}</button>}
    </div>
    {status === "ready" && <HelpLine onNavigate={onNavigate} />}
    {pageError && <p className="danger-text" role="alert">{pageError}</p>}
    {status === "loading" && <p className="subtle" role="status">{t("Loading your family…")}</p>}
    {status === "error" && <div className="panel empty-state" role="alert">
      <h2>{t("Couldn't load your family")}</h2>
      <p className="subtle">{t("Check that Home Radar is running, then try again.")}</p>
      <button onClick={() => { setStatus("loading"); load(); }}>{t("Try again")}</button>
    </div>}
    {draft && <PersonForm draft={draft} devices={devices} people={people} busy={busy} error={formError} onChange={setDraft} onSave={save} onCancel={() => setDraft(null)} />}
    {status === "ready" && people.length === 0 && !draft && <PeopleEmpty onAdd={() => startEdit(null)} />}
    {status === "ready" && people.length > 0 && <ul className="family-list">
      {people.map((person) => <PersonCard key={person.id} person={person} devices={devices} busy={busy} onReload={load} onNavigate={onNavigate} onEdit={startEdit} onDelete={remove} onPause={pause} onResume={resume} onBlock={setBlocking} />)}
    </ul>}
    {status === "ready" && !draft && <Slot name="family" people={people} devices={devices} reload={load} onNavigate={onNavigate} />}
    {blocking && <PersonCategories person={blocking} onSaved={(updated) => updated && replacePerson(updated)} onClose={() => setBlocking(null)} onSetUp={onNavigate && (() => { setBlocking(null); onNavigate("Protection"); })} />}
  </section>;
}
