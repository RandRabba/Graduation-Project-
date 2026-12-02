/// The doctor's prescriptions, stored in Firestore.
///
/// They are in `conversations/{doctorUid}_{patientUid}/prescriptions`, next to the chat. The dashboard works out
/// every prescription version from the doctor's consultations and the backend writes them there; the patient only
/// reads them (`firebase/firestore.rules` gives the patient no write). Not behind the paid chat.
library;

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';

import 'app_error.dart';
import 'firestore_conversation.dart';
import 'models.dart';
import 'repositories.dart';

const _statuses = {'active', 'replaced', 'stopped', 'completed'};
final _clock = RegExp(r'^([01]\d|2[0-3]):[0-5]\d$');
final _day = RegExp(r'^(\d{4})-(\d{2})-(\d{2})$');

/// A "YYYY-MM-DD" text as a date (local midnight), or null when it is not a real date.
DateTime? parseDay(Object? text) {
  if (text is! String) return null;
  final m = _day.firstMatch(text);
  if (m == null) return null;
  final y = int.parse(m[1]!), mo = int.parse(m[2]!), d = int.parse(m[3]!);
  final date = DateTime(y, mo, d);
  return date.year == y && date.month == mo && date.day == d ? date : null;
}

/// A stored prescription version, or null when it is incomplete (no drug, dose, unit, start or known status).
Prescription? prescriptionFromData(String id, Map<String, dynamic> d) {
  final drug = d['drugName'], dose = d['dose'], unit = d['unit'];
  final status = d['status'], start = parseDay(d['startDate']);
  if (drug is! String ||
      drug.trim().isEmpty ||
      dose is! num ||
      dose <= 0 ||
      unit is! String ||
      unit.trim().isEmpty ||
      status is! String ||
      !_statuses.contains(status) ||
      start == null) {
    return null;
  }
  final times = d['times'], startAt = d['startAt'];
  return Prescription(
    id: id,
    drug: drug.trim(),
    dose: dose.toDouble(),
    unit: unit.trim(),
    route: d['route'] is String ? d['route'] as String : '',
    frequency: d['frequency'] is String ? d['frequency'] as String : '',
    times: [
      if (times is List)
        for (final t in times)
          if (t is String && _clock.hasMatch(t)) t,
    ],
    start: start,
    end: parseDay(d['endDate']),
    status: status,
    startAt: startAt is Timestamp ? startAt.toDate() : null,
  );
}

/// The prescriptions taken on [today] (by drug name), and the others (newest start first).
({List<Prescription> current, List<Prescription> previous}) splitPrescriptions(
  Iterable<Prescription> all,
  DateTime today,
) {
  final current = [for (final p in all) if (p.isCurrent(today)) p]
    ..sort((a, b) => a.drug.toLowerCase().compareTo(b.drug.toLowerCase()));
  final previous = [for (final p in all) if (!p.isCurrent(today)) p]
    ..sort((a, b) => b.start.compareTo(a.start));
  return (current: current, previous: previous);
}

/// "500", "0.5": a whole dose without ".0".
String formatDose(double dose) =>
    dose == dose.roundToDouble() ? dose.toInt().toString() : dose.toString();

/// The prescriptions of the doctor the signed-in patient is linked to.
class FirestorePrescriptionRepository implements PrescriptionRepository {
  FirestorePrescriptionRepository({
    FirebaseFirestore? firestore,
    String? Function()? uid,
  }) : _firestore = firestore,
       _uid = uid ?? (() => FirebaseAuth.instance.currentUser?.uid);

  final FirebaseFirestore? _firestore;
  final String? Function() _uid;

  FirebaseFirestore get _db => _firestore ?? FirebaseFirestore.instance;

  @override
  Future<List<Prescription>> list() async {
    final me = _uid();
    if (me == null) throw const AppException('error_generic');
    try {
      final snap = await (await findConversation(_db, me))
          .collection('prescriptions')
          .limit(500)
          .get();
      return [
        for (final d in snap.docs)
          ?prescriptionFromData(d.id, d.data()),
      ];
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }
}
