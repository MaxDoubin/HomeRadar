import { useEffect, useState } from "react";
import { api } from "../api";

// Bedtime schedules and CISA vulnerability matches for the Home page cards. `failed` says
// which of them couldn't be loaded, so a card never keeps saying "Checking…". What was
// loaded before stays on screen, and both are asked for again once Home Radar is back.
export function useHouseholdChecks(deviceCount, offline = false) {
  const [bedtime, setBedtime] = useState(null);
  const [vulnerabilities, setVulnerabilities] = useState(null);
  const [failed, setFailed] = useState({});
  const ask = (key, path, set) => api(path)
    .then((result) => { set(result); setFailed((all) => ({ ...all, [key]: false })); })
    .catch(() => setFailed((all) => ({ ...all, [key]: true })));
  const loadVulnerabilities = () => ask("vulnerabilities", "/vulnerabilities", setVulnerabilities);
  useEffect(() => {
    // Home Radar is away: say so now rather than wait for an answer that may take minutes
    // to fail. The answers still decide, and both are asked for again once it is back.
    if (offline) setFailed({ bedtime: true, vulnerabilities: true });
    ask("bedtime", "/bedtime", setBedtime);
    loadVulnerabilities();
  }, [deviceCount, offline]);
  return { bedtime, vulnerabilities, failed, loadVulnerabilities };
}
