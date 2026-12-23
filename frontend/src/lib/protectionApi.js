// Thin wrappers over the shared api() helper for the protection, internet-health,
// router-checkup and privacy endpoints. Keeping the paths here means pages and tests
// share one spelling of each URL.
import { api, getStoredToken, tokenReady } from "../api";
import { t } from "./i18n";

const post = (path, body) => api(path, { method: "POST", ...(body ? { body: JSON.stringify(body) } : {}) });

export const getProtectionStatus = () => api("/protection/status");
export const getProtectionSetup = () => api("/protection/setup");
export const runProtectionSelfTest = () => post("/protection/self-test");
export const confirmAddress = (address) => post("/protection/address/confirm", { address });
export const checkLanAccess = () => post("/protection/lan-access/check");
export const setAddressReserved = (address, reserved) => post("/protection/address/reserved", { address, reserved });

// True while the filter runs. When it doesn't, no address would work, so that problem comes first.
const running = (status) => Boolean(status?.dns?.listening) && status.level !== "off";

// True while the Mac that Home Radar runs on doesn't let it talk to the devices at home. That
// comes before everything else, also while the filter is off: Home Radar can't find devices either.
export const macHoldsBack = (status) => status?.lan_access?.state === "held_back";

// True when this computer's address changed and the router may still send devices to the old one.
export const addressMoved = (status) => running(status) && !macHoldsBack(status) && status.address?.state === "moved";

// After "Yes, I moved it", until the first device asks at the new address:
// { old, since, overdue }. `overdue` means it is time to check the router again.
export const addressWaiting = (status) => (running(status) && !macHoldsBack(status) && status.address?.waiting) || null;

export const getHealthStatus = () => api("/internet-health/status");
export const getHealthHistory = (range = "24h") => api(`/internet-health/history?range=${encodeURIComponent(range)}`);
export const getOutages = (limit = 50) => api(`/internet-health/outages?limit=${limit}`);
export const runHealthCheck = () => post("/internet-health/check");

export const getRouterCheckup = () => api("/router-checkup");
export const runRouterCheckup = () => post("/router-checkup");

export const getPrivacyConnections = () => api("/privacy/connections");
export const getRetention = () => api("/privacy/retention");
export const saveRetention = (values) => api("/privacy/retention", { method: "PATCH", body: JSON.stringify(values) });
export const requestDeleteHistory = (scope) => post("/privacy/delete-history/request", { scope });
export const confirmDeleteHistory = (confirmation_token, scope, delete_backups = false) => post("/privacy/delete-history", { confirmation_token, scope, delete_backups });

// Download the export as a file. fetch() is used directly because api() always parses JSON.
export async function downloadExport(format = "json") {
  await tokenReady();
  const token = getStoredToken();
  const response = await fetch(`${import.meta.env.VITE_API_ROOT || ""}/privacy/export?format=${encodeURIComponent(format)}`, {
    headers: token ? { "X-HomeRadar-Token": token } : {},
    cache: "no-store",
  });
  if (!response.ok) throw new Error(t("Download failed ({status})", { status: response.status }));
  const blob = await response.blob();
  const filename = format === "csv" ? "homeradar-export.zip" : "homeradar-export.json";
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return filename;
}
