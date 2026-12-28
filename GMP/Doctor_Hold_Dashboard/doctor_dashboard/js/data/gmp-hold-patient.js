// The patient's account id (Firebase uid) for the GMP Critical Glucose Hold page, read from the System Backend's
// patient-info answer. READ ONLY: one GET through the System Backend's authenticated API; nothing is written there.
import { http } from './http.js';

export async function patientUid(id, get = p => http.get(p)) {
  const n = Number(id);
  if (!Number.isInteger(n) || n <= 0) return null;
  const info = await get(`/patients/${n}/patient-info`);
  return typeof info?.patient_uid === 'string' ? info.patient_uid : null;
}
