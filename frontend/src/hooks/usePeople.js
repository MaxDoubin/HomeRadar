import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { readClock } from "../lib/householdClock";
import { stateEnd, stateNeedsClock } from "../lib/internetState";
import { parseTimestamp } from "../lib/time";

// A card says what somebody's internet is doing "right now", so an open page looks again every
// minute, sooner when a pause or a bedtime begins or ends.
export const LOOK_AGAIN_MS = 60_000;
const AFTER_THE_END_MS = 500;

const rows = (answer, key) => (Array.isArray(answer) ? answer : answer?.[key] || []);

function nextEnd(people, now) {
  const ends = people.flatMap((person) => [stateEnd(person.internet_state), person.paused ? parseTimestamp(person.paused_until)?.getTime() : null]);
  return Math.min(...ends.filter((end) => end > now));
}

// The people and devices of the Family page. status is "loading", "ready" or "error"; a look
// the page takes by itself never shows an error, it only fails to bring news.
export function usePeople() {
  const [people, setPeople] = useState([]);
  const [devices, setDevices] = useState([]);
  const [status, setStatus] = useState("loading");
  const [looks, setLooks] = useState(0);
  const clock = useRef(null);
  const changes = useRef(0); // an answer asked for before a change must not undo it on the page

  // Each state carries the household's clock and when it was read (lib/internetState.js).
  const settle = useCallback(async (list) => {
    if (!clock.current && list.some((person) => stateNeedsClock(person.internet_state))) clock.current = readClock(await api("/bedtime").catch(() => null));
    const readAt = Date.now();
    return list.map((person) => (person.internet_state ? { ...person, internet_state: { ...person.internet_state, readAt, clock: clock.current } } : person));
  }, []);
  const ask = useCallback(async () => {
    const [peopleAnswer, deviceAnswer] = await Promise.all([api("/people"), api("/devices").catch(() => null)]);
    return [await settle(rows(peopleAnswer, "people")), deviceAnswer && rows(deviceAnswer, "devices")];
  }, [settle]);

  const load = useCallback(async () => {
    changes.current += 1;
    try {
      const [peopleList, deviceList] = await ask();
      setPeople(peopleList);
      setDevices(deviceList || []);
      setStatus("ready");
    } catch {
      setStatus("error");
    }
  }, [ask]);
  useEffect(() => { load(); }, [load]);

  const look = useCallback(async () => {
    setLooks((count) => count + 1); // draws again, so that nothing outdated stays, and sets the next timer
    const before = changes.current;
    try {
      const [peopleList, deviceList] = await ask();
      if (before !== changes.current) return;
      setPeople(peopleList);
      if (deviceList) setDevices(deviceList);
    } catch { /* the next look may bring news */ }
  }, [ask]);

  const ready = status === "ready";
  useEffect(() => {
    if (!ready) return undefined;
    const onVisible = () => { if (document.visibilityState === "visible") look(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [ready, look]);
  const timely = ready && people.some((person) => person.internet_state || person.paused);
  // A new timer only after news or a look: the app draws this page again every few seconds,
  // and a timer that started over each time would never end.
  useEffect(() => {
    if (!timely) return undefined;
    const now = Date.now();
    const timer = setTimeout(() => { if (document.visibilityState !== "hidden") look(); }, Math.min(LOOK_AGAIN_MS, nextEnd(people, now) - now + AFTER_THE_END_MS));
    return () => clearTimeout(timer);
  }, [timely, people, looks, look]);

  const replacePerson = async (updated) => {
    changes.current += 1;
    const [person] = await settle([updated]);
    setPeople((list) => list.map((entry) => (entry.id === person.id ? person : entry)));
  };
  const removePerson = (id) => { changes.current += 1; setPeople((list) => list.filter((entry) => entry.id !== id)); };
  const retry = () => { setStatus("loading"); load(); };
  return { people, devices, status, load, retry, replacePerson, removePerson };
}
