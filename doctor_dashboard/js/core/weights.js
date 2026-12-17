// The patient's body weights from the Patient App (Mi Smart Scale 2 or typed in), as GET /patients/{id}/weights sends
// them: [{id, kg, heightCm, bmi, at, src: 'mi_scale_2'|'manual'}], newest first. Pure data, no DOM.
import { bmi } from './record.js';

// The limits the Patient App, the Firestore rules and the backend apply
const num = (v, lo, hi) => (typeof v === 'number' && Number.isFinite(v) && v >= lo && v <= hi ? v : null);

// Valid weights only, newest first; the BMI is worked out again from kg and heightCm. null stays null: the weights
// could not be loaded (the section says so instead of "no weight recorded")
export function cleanWeights(ws) {
  if (ws === null) return null;
  const out = [];
  for (const w of Array.isArray(ws) ? ws : []) {
    const kg = num(w?.kg, 2, 300), at = Number.isFinite(w?.at) ? w.at : null;
    if (kg === null || at === null) continue;
    const heightCm = num(w.heightCm, 50, 250);
    out.push({ id: String(w.id ?? at), kg, heightCm, bmi: bmi(kg, heightCm), at, src: w.src === 'mi_scale_2' ? 'mi_scale_2' : 'manual' });
  }
  return out.sort((a, b) => b.at - a.at);
}

// Latest, previous and the change between them (kg, 2 decimals), from cleanWeights (newest first)
export function weightSummary(ws) {
  const latest = ws?.[0] ?? null, previous = ws?.[1] ?? null;
  return { latest, previous, change: latest && previous ? Math.round((latest.kg - previous.kg) * 100) / 100 : null };
}

// 56.35, 70.1, 70.0: as the Patient App shows a weight
export const kgText = kg => { const s = kg.toFixed(2); return s.endsWith('0') ? s.slice(0, -1) : s; };
