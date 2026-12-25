import { useEffect, useSyncExternalStore } from "react";
import { api } from "../api";

// Who is using this dashboard, and may they change things? It only decides what is drawn (a
// button that would be refused is not offered). What is allowed is decided by the appliance.
//
//   const { role, canChange, demo, name } = useAccess();
//
// `role` is "parent" or "viewer". As long as nothing else is known everyone is a parent, as
// before there were roles: an answer that never comes must not lock a family out.
//
// GET /access/me does not exist yet. Asking anyway would leave an error in the console of
// every visit, so the question starts with the route: useAccess.test.js fails as soon as
// docs/API.md lists it, until this is true.
export const ACCESS_ROUTE = false;

const EVERYONE = { role: "parent", canChange: true, demo: false, name: "" };
let current = EVERYONE;
let asked = null;
const listeners = new Set();
const subscribe = (listener) => { listeners.add(listener); return () => listeners.delete(listener); };

function read(answer) {
  const role = answer?.role === "viewer" ? "viewer" : "parent";
  return {
    role,
    canChange: typeof answer?.can_change === "boolean" ? answer.can_change : role === "parent",
    demo: answer?.demo === true,
    name: typeof answer?.name === "string" ? answer.name : "",
  };
}

// Asks (again): after a PIN was entered, for example.
export function refreshAccess() {
  asked = Promise.resolve(api("/access/me")).then(read, () => EVERYONE).then((next) => {
    current = next;
    listeners.forEach((listener) => listener());
  });
  return asked;
}

export function useAccess(exists = ACCESS_ROUTE) {
  useEffect(() => { if (exists && !asked) refreshAccess(); }, [exists]);
  return useSyncExternalStore(subscribe, () => current);
}

// Tests only: what the appliance would say, or nothing to forget it.
export function pretendAccess(answer) {
  current = answer ? read(answer) : EVERYONE;
  asked = answer ? Promise.resolve() : null;
  listeners.forEach((listener) => listener());
}
