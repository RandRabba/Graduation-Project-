// Which patients the dashboard may show. Pure functions (no DOM, no storage), so they can be unit-tested.
//
// RULE: a patient appears in the dashboard only after linking to this doctor, and linking happens only when the
// patient types the doctor's code in the Patient App. A patient without linkedAt is never shown anywhere.

// pool: the raw patient records { id: record }. linked: { id: linkedAt } recorded in this browser (mock mode:
// localStorage 'dms-linked', written when a demo code is redeemed). api: true when the data comes from the backend,
// which already returns only the patients linked to this doctor, so nothing is filtered (unchanged).
// Returns the visible records, each with its effective linkedAt.
export function visiblePatients(pool = {}, linked = {}, { api = false } = {}) {
  if (api) return pool;
  const out = {};
  for (const [id, p] of Object.entries(pool ?? {})) {
    const at = linkedAtOf(p, linked?.[id]);
    if (at !== null) out[id] = at === p.linkedAt ? p : { ...p, linkedAt: at };
  }
  return out;
}
const linkedAtOf = (p, rec) => (Number.isFinite(p?.linkedAt) ? p.linkedAt : Number.isFinite(rec) ? rec : null);

// Demo only (mock mode): the patient "types" a pending code. The code becomes used (usedAt = t) and the next
// unlinked patient of the pool (lowest id) is linked at t. Returns { pid, codes, linked } with the new lists,
// or { error: 'code' } (no such pending code) / { error: 'none' } (no unlinked patient left). Inputs are not changed.
export function redeemCode(codes, pool, linked, codeId, t) {
  const c = (codes ?? []).find(x => x.id === codeId && x.st === 'pending');
  if (!c) return { error: 'code' };
  const pid = Object.keys(pool ?? {}).map(Number).sort((a, b) => a - b).find(id => linkedAtOf(pool[id], linked?.[id]) === null);
  if (pid === undefined) return { error: 'none' };
  return { pid, codes: codes.map(x => (x.id === codeId ? { ...x, st: 'used', usedAt: t } : x)), linked: { ...(linked ?? {}), [pid]: t } };
}
