import { useEffect, useRef, useState } from "react";
import { dashboardSocket, reauthenticate } from "../api";

export const BACKOFF_BASE_MS = 1000;
export const BACKOFF_MAX_MS = 30000;
export const AUTH_FAILED_CODE = 4401;

// Exponential backoff 1s, 2s, 4s ... capped at 30s, with up to 50% jitter so a
// restarted appliance is not hit by every open tab at the same instant.
export function backoffDelay(attempt, random = Math.random) {
  const ceiling = Math.min(BACKOFF_MAX_MS, BACKOFF_BASE_MS * 2 ** attempt);
  return Math.round(ceiling * (0.5 + random() * 0.5));
}

// Keeps one live dashboard WebSocket for the lifetime of the component.
// - never reconnects after unmount (disposed flag + timer cleanup)
// - backs off between attempts; the counter resets on the first snapshot
// - close code 4401 (token rejected) clears the token and re-runs pairing
// onSnapshot is read through a ref, so changing it never reconnects.
export function useDashboardSocket(onSnapshot) {
  const [connected, setConnected] = useState(false);
  const handler = useRef(onSnapshot);
  useEffect(() => { handler.current = onSnapshot; });

  useEffect(() => {
    let disposed = false;
    let socket = null;
    let timer = null;
    let attempt = 0;

    const reconnectSoon = () => {
      if (disposed) return;
      clearTimeout(timer);
      timer = setTimeout(connect, backoffDelay(attempt));
      attempt += 1;
    };

    function connect() {
      if (disposed) return;
      let lost = false;
      const current = dashboardSocket((snapshot) => {
        if (disposed || socket !== current) return;
        attempt = 0;
        setConnected(true);
        handler.current?.(snapshot);
      });
      socket = current;
      const handleLost = (event) => {
        if (lost || disposed || socket !== current) return; // onerror + onclose both fire
        lost = true;
        setConnected(false);
        if (event?.code === AUTH_FAILED_CODE) {
          Promise.resolve(reauthenticate())
            .then(() => { attempt = 0; if (!disposed) connect(); })
            .catch(reconnectSoon);
          return;
        }
        reconnectSoon();
      };
      current.onclose = handleLost;
      current.onerror = (event) => { handleLost(event); current.close?.(); };
    }

    connect();
    return () => {
      disposed = true;
      clearTimeout(timer);
      socket?.close?.();
    };
  }, []);

  return connected;
}
