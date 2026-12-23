import { useEffect, useRef } from "react";

export const LIST_REFRESH_MS = 15000;

// Home Radar downloads a missing list by itself. While a screen says one is missing, look
// again now and then so the note goes away once the list is here.
export function useListRefresh(waiting, refresh) {
  const latest = useRef(refresh);
  latest.current = refresh;
  useEffect(() => {
    if (!waiting) return undefined;
    const timer = setInterval(() => { if (!document.hidden) latest.current(); }, LIST_REFRESH_MS);
    return () => clearInterval(timer);
  }, [waiting]);
}

// Takes only the list states from a fresh reply, so a choice being saved is never touched.
export function withListStates(data, reply) {
  const fresh = new Map((reply?.categories || []).map((row) => [row.id, row]));
  return data && { ...data, categories: data.categories.map((row) => (fresh.has(row.id) ? { ...row, list_state: fresh.get(row.id).list_state, domain_count: fresh.get(row.id).domain_count } : row)) };
}
