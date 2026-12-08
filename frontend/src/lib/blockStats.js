// Splits today's blocked count into honest buckets. `traffic.blocked` counts every
// refused lookup (ads and trackers included), so it is only called "threats" when the
// backend sends the optional threats_blocked / trackers_blocked breakdown.
const count = (value) => (Number.isFinite(Number(value)) && Number(value) > 0 ? Number(value) : 0);

export function blockStats(traffic = {}) {
  const has = (key) => traffic[key] !== undefined && traffic[key] !== null;
  const split = has("threats_blocked") || has("trackers_blocked");
  return { split, total: count(traffic.blocked), threats: count(traffic.threats_blocked), trackers: count(traffic.trackers_blocked) };
}
