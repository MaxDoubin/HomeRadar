import React, { useCallback, useEffect, useState } from "react";
import { useChoiceSaves } from "../hooks/useChoiceSaves";
import { useListRefresh, withListStates } from "../hooks/useListRefresh";
import { getDeviceCategories, isBlocked, isBroad, saveError, setDeviceCategory } from "../lib/categories";
import { isMissing } from "../lib/dnsApi";
import { t } from "../lib/i18n";
import { CategoryPicker, listsMessage, LoadFailed, ProtectionOff, sameAsHome } from "./CategoryPicker";

// "What to block" for one device, in the device drawer. Self-contained: give it a deviceId.
// A choice made here wins over the person's and the home's. onSetUp opens the Protection page.
export function DeviceCategories({ deviceId, onSetUp }) {
  const [data, setData] = useState(null); // as saved; `pending` lies on top of it
  const [status, setStatus] = useState("loading");
  const [notes, setNotes] = useState({});
  const [errors, setErrors] = useState({});
  const [warned, setWarned] = useState([]);
  const { pending, submit } = useChoiceSaves();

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

  const choose = async (row, mode) => {
    setNotes({});
    setErrors((current) => ({ ...current, [row.id]: "" }));
    setWarned((current) => current.filter((id) => id !== row.id));
    const { final, error } = await submit({ [row.id]: mode }, async () => {
      await setDeviceCategory(deviceId, row.id, mode);
      setData((current) => ({ ...current, categories: current.categories.map((item) => (item.id === row.id ? { ...item, mode } : item)) }));
    });
    if (!final) return;
    if (error) { setErrors((current) => ({ ...current, [row.id]: saveError(error) })); return; }
    setNotes({ [row.id]: t("Saved.") });
    if (mode === "on" && isBroad(row.id)) setWarned((current) => [...current, row.id]);
  };

  const person = data?.person;
  const rows = (data?.categories || []).map((row) => (row.id in pending ? { ...row, mode: pending[row.id] } : row));
  const theirs = (row) => person?.choices?.[row.id];
  const lists = listsMessage(rows, (row) => isBlocked(row, theirs(row) ? theirs(row) === "on" : row.household_enabled));
  useListRefresh(Boolean(lists), () => getDeviceCategories(deviceId).then((reply) => setData((current) => withListStates(current, reply))).catch(() => {}));

  if (status === "missing") return null;
  const followLabel = (row) => {
    if (!theirs(row)) return sameAsHome(row.household_enabled);
    return theirs(row) === "on" ? t("Same as {name} (blocked)", { name: person.name }) : t("Same as {name} (allowed)", { name: person.name });
  };
  return <section className="device-categories" aria-label={t("What to block on this device")}>
    <h4>{t("What to block")}</h4>
    <p className="subtle">{person
      ? t("This device belongs to {name}. A choice you make here is only for this device, and it wins until you change the same thing for {name}.", { name: person.name })
      : t("A choice you make here is only for this device.")}</p>
    {status === "loading" && <p className="subtle" role="status">{t("Loading…")}</p>}
    {status === "error" && <LoadFailed onRetry={() => { setStatus("loading"); load(); }} />}
    {status === "ready" && <>
      {data.protection_on === false && <ProtectionOff onSetUp={onSetUp} />}
      {lists && <p className="category-lists-note">{lists}</p>}
      <CategoryPicker rows={rows} idBase={`device-${deviceId}-block`} followLabel={followLabel} pending={pending} notes={notes} errors={errors} warned={warned} onDismissWarning={(id) => setWarned((current) => current.filter((item) => item !== id))} onChoose={choose} />
    </>}
  </section>;
}
