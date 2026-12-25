import { useEffect, useState } from "react";
import { getProtectionStatus } from "../lib/protectionApi";

// Protection coverage for Home: undefined while loading, null if it could not be
// loaded, otherwise the GET /protection/status answer. `refreshKey` reloads it when
// the dashboard data changes (a device joined, protection was switched).
export function useProtectionStatus(refreshKey) {
  const [status, setStatus] = useState(undefined);
  useEffect(() => {
    let cancelled = false;
    getProtectionStatus().then((result) => { if (!cancelled) setStatus(result || null); }).catch(() => { if (!cancelled) setStatus(null); });
    return () => { cancelled = true; };
  }, [refreshKey]);
  return status;
}
