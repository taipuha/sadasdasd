// Small pure helpers shared by the scheduler and its Node-based tests.
export function chooseDifferent(count, previous, random = Math.random) {
  if (!Number.isInteger(count) || count < 2) throw new RangeError('need at least two choices');
  const choices = Array.from({ length: count }, (_, i) => i).filter(i => i !== previous);
  return choices[Math.min(choices.length - 1, Math.floor(random() * choices.length))];
}
export function reserveCooldown(map, key, now, duration) {
  if ((map.get(key) ?? 0) > now) return false;
  map.set(key, now + duration);
  return true;
}
export function pruneCooldowns(map, now) {
  for (const [key, until] of map) if (until <= now) map.delete(key);
}
