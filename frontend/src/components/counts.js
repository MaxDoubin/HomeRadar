import { t } from "../lib/i18n";

// Counts with separate singular and plural source strings (never concatenated fragments).
export const deviceCount = (n) => (n === 1 ? t("{count}\u00a0device", { count: n }) : t("{count}\u00a0devices", { count: n }));
export const resultCount = (n) => (n === 1 ? t("{count}\u00a0result", { count: n }) : t("{count}\u00a0results", { count: n }));
export const entryCount = (n) => (n === 1 ? t("{count}\u00a0entry", { count: n }) : t("{count}\u00a0entries", { count: n }));
