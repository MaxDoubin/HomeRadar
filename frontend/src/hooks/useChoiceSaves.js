import { useCallback, useRef, useState } from "react";

// Saves choices one request at a time, in the order they were made, and never drops one.
// What the person picked is in `pending` ({ id: value }) until the server has answered, so a
// screen shows `id in pending ? pending[id] : saved value` and falls back by itself when a
// save fails. Picking the same row again before its turn replaces the waiting save.
export function useChoiceSaves() {
  const [pending, setPending] = useState({});
  const latest = useRef({}); // id -> { value, job } of the newest choice still being saved
  const queue = useRef(Promise.resolve());

  const publish = () => setPending(Object.fromEntries(Object.entries(latest.current).map(([id, item]) => [id, item.value])));

  // Runs `work` after everything already waiting. `work` handles its own errors.
  const enqueue = useCallback((work) => {
    const run = queue.current.then(work);
    queue.current = run.catch(() => {});
    return run;
  }, []);

  // `save` sends the request and stores the reply before it resolves. Resolves to
  // { final, error }: `final` is false when a newer choice took over in the meantime.
  const submit = useCallback((changes, save) => {
    const ids = Object.keys(changes);
    const job = { single: ids.length === 1 };
    for (const id of ids) latest.current[id] = { value: changes[id], job };
    publish();
    return enqueue(async () => {
      const mine = (id) => latest.current[id]?.job === job;
      if (job.single && !mine(ids[0]) && latest.current[ids[0]]?.job.single) return { final: false };
      let error = null;
      try { await save(); } catch (err) { error = err; }
      const settled = ids.filter(mine);
      for (const id of settled) delete latest.current[id];
      publish();
      return { final: settled.length > 0, error };
    });
  }, [enqueue]);

  return { pending, submit, enqueue };
}
