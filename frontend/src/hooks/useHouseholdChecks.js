import { useEffect, useState } from "react";
import { api } from "../api";

// Bedtime schedules and CISA vulnerability matches for the Home page cards.
export function useHouseholdChecks(deviceCount) {
  const [bedtime, setBedtime] = useState(null);
  const [vulnerabilities, setVulnerabilities] = useState(null);
  const loadVulnerabilities = () => api("/vulnerabilities").then(setVulnerabilities).catch(() => setVulnerabilities(null));
  useEffect(() => {
    api("/bedtime").then(setBedtime).catch(() => setBedtime(null));
    loadVulnerabilities();
  }, [deviceCount]);
  return { bedtime, vulnerabilities, loadVulnerabilities };
}
