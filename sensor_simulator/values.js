// What the simulator sends. It holds no medical rules: each button only picks a
// number from a range. The Patient App decides what that number means.

export const SOURCE = 'simulator';

export const SCENARIOS = Object.freeze({
  normal: { label: 'Normal', min: 70, max: 180 },
  low: { label: 'Low', min: 54, max: 69 },
  high: { label: 'High', min: 181, max: 250 },
  critical_low: { label: 'Critical low', min: 40, max: 53 },
  critical_high: { label: 'Critical high', min: 251, max: 350 },
});

// The Patient App accepts 20 to 600 for a typed reading.
export const CUSTOM_MIN = 20;
export const CUSTOM_MAX = 600;

export function randomValue(key, random = Math.random) {
  const s = SCENARIOS[key];
  if (!s) throw new Error(`Unknown scenario: ${key}`);
  return s.min + Math.floor(random() * (s.max - s.min + 1));
}

export function parseCustomValue(text) {
  const t = String(text).trim();
  if (!/^\d+$/.test(t)) return null;
  const n = Number(t);
  return n >= CUSTOM_MIN && n <= CUSTOM_MAX ? n : null;
}

// Guards against using a real account by mistake. It is not a security boundary:
// Firestore rules already limit every account to its own readings.
export function isTestPatient(profile) {
  return profile?.role === 'patient' && profile?.testAccount === true;
}

// Same shape as readingDocId in the Patient App: source-unixSeconds.
export function readingId(at) {
  return `${SOURCE}-${Math.floor(at.getTime() / 1000)}`;
}

export function readingData(value, at) {
  return { value, at, source: SOURCE };
}
