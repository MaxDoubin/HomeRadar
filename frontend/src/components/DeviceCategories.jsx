import React, { useCallback, useEffect, useState } from "react";
import { getDeviceCategories, isBroad, setDeviceCategory } from "../lib/categories";
import { isMissing } from "../lib/dnsApi";
import { friendlyError } from "../lib/format";
import { t } from "../lib/i18n";
import { CategoryPicker, sameAsHome } from "./CategoryPicker";
import { Notice } from "./Notice";

// "What to block" for one device, in the device drawer. Self-contained: give it a deviceId.
// A choice made here wins over the person's and the home's.
export function DeviceCategories({ deviceId }) {
  const [data, setData] = useState(null);
  const [status, setStatus] = useState("loading");
  const [busy, setBusy] = useState(false);
  const [notes, setNotes] = useState({});
  const [errors, setErrors] = useState({});
  const [warned, setWarned] = useState([]);

  const load = useCallback(async () => {
    try {
      const reply = await getDeviceCategories(deviceId);
      setData(reply);
      setStatus(Array.isArray(reply?.categories) ? "ready" : "missing");
    } catch (err) {
      setStatus(isMissing(err) ? "missing" : "error");
    }
  }, [deviceId]);
  useEffect(() => { load(); }, [load]);

  const setMode = (id, mode) => setData((current) => ({ ...current, categories: current.categories.map((row) => (row.id === id ? { ...row, mode } : row)) }));
  const choose = async (row, mode) => {
    if (busy) return;
    setBusy(true);
    setNotes({}); setErrors({});
    setMode(row.id, mode);
    try {
      await setDeviceCategory(deviceId, row.id, mode);
      setNotes({ [row.id]: t("Saved.") });
      setWarned(mode === "on" && isBroad(row.id) ? [row.id] : []);
    } catch (err) {
      setMode(row.id, row.mode);
      setErrors({ [row.id]: t("Couldn't save that, so nothing changed. {reason}", { reason: friendlyError(err) }) });
    } finally {
      setBusy(false);
    }
  };

  if (status === "missing") return null;
  const person = data?.person;
  const followLabel = (row) => {
    const theirs = person?.choices?.[row.id];
    if (!theirs) return sameAsHome(row.household_enabled);
    return theirs === "on" ? t("Same as {name} (blocked)", { name: person.name }) : t("Same as {name} (allowed)", { name: person.name });
  };
  return <section className="device-categories" aria-label={t("What to block on this device")}>
    <h3>{t("What to block")}</h3>
    <p className="subtle">{person
      ? t("This device belongs to {name}. A choice you make here is only for this device, and it wins until you change the same thing for {name}.", { name: person.name })
      : t("A choice you make here is only for this device.")}</p>
    {status === "loading" && <p className="subtle" role="status">{t("Loading…")}</p>}
    {status === "error" && <div className="category-failed"><Notice tone="warn" text={t("Couldn't load what is being blocked.")} /><button type="button" onClick={() => { setStatus("loading"); load(); }}>{t("Try again")}</button></div>}
    {status === "ready" && <>
      {data.protection_on === false && <Notice tone="warn" text={t("Protection isn't running, so nothing is blocked right now. Your choices are saved and start working as soon as protection is on.")} />}
      <CategoryPicker rows={data.categories} idBase={`device-${deviceId}-block`} followLabel={followLabel} busy={busy} notes={notes} errors={errors} warned={warned} onDismissWarning={() => setWarned([])} onChoose={choose} />
    </>}
  </section>;
}
