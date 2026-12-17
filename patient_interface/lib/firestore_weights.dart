/// The patient's weight records, stored in Firestore.
///
/// One document per weigh-in in `patients/{uid}/weights`, named `<source>-<unix seconds>`
/// so the same reading can never be stored twice. Only the patient reads and writes them
/// (`firebase/firestore.rules` also checks every field); the doctor reads them through the
/// backend (`GET /patients/{id}/weights`, linked patients only). Caregivers have no access.
library;

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';

import 'app_error.dart';
import 'repositories.dart';
import 'weight.dart';

/// Id of the document that stores [r]: one reading per source and second.
String weightDocId(WeightReading r) => weightReadingId(r);

/// The fields stored for [r]. `createdAt` is added when saving. Optional fields are
/// left out when empty (the rules accept exactly these keys).
Map<String, Object?> weightToData(WeightReading r) => <String, Object?>{
  'kg': r.kg,
  if (r.heightCm != null) 'heightCm': r.heightCm,
  'at': Timestamp.fromDate(r.at),
  'source': r.source,
  if (r.steady != null) 'steady': r.steady,
  if (r.raw != null) 'raw': r.raw,
};

/// Reads a stored weight back; null when the document is broken (no weight or no
/// time), so one bad record never hides the others. A height out of range is dropped.
WeightReading? weightFromData(String id, Map<String, dynamic> d) {
  final kg = d['kg'],
      at = d['at'],
      height = d['heightCm'],
      source = d['source'];
  if (kg is! num || !validWeightKg(kg) || at is! Timestamp) return null;
  return WeightReading(
    id: id,
    kg: kg.toDouble(),
    heightCm: height is num && validHeightCm(height) ? height.toDouble() : null,
    at: at.toDate(),
    source: source is String && kWeightSources.contains(source)
        ? source
        : kWeightSourceManual,
    steady: d['steady'] is bool ? d['steady'] as bool : null,
    raw: d['raw'] is String ? d['raw'] as String : null,
  );
}

class _Page implements Paged<WeightReading> {
  _Page(this.items, this.nextBefore);

  @override
  final List<WeightReading> items;

  @override
  final DateTime? nextBefore;
}

/// The signed-in patient's weights.
class FirestoreWeightRepository implements WeightRepository {
  FirestoreWeightRepository({
    FirebaseFirestore? firestore,
    String? Function()? uid,
  }) : _firestore = firestore,
       _uid = uid ?? (() => FirebaseAuth.instance.currentUser?.uid);

  final FirebaseFirestore? _firestore;
  final String? Function() _uid;

  FirebaseFirestore get _db => _firestore ?? FirebaseFirestore.instance;

  CollectionReference<Map<String, dynamic>> _weights() {
    final me = _uid();
    if (me == null) throw const AppException('error_generic');
    return _db.collection('patients').doc(me).collection('weights');
  }

  @override
  Future<Paged<WeightReading>> history({
    int limit = 50,
    DateTime? before,
  }) async {
    try {
      Query<Map<String, dynamic>> q = _weights().orderBy(
        'at',
        descending: true,
      );
      if (before != null) {
        q = q.where('at', isLessThan: Timestamp.fromDate(before));
      }
      final snap = await q.limit(limit).get();
      final docs = snap.docs;
      final items = <WeightReading>[
        for (final d in docs) ?weightFromData(d.id, d.data()),
      ];
      // a full page means there may be older ones; continue from the last document,
      // even when that one was broken and left out
      DateTime? next;
      if (docs.isNotEmpty && docs.length == limit) {
        final last = docs.last.data()['at'];
        next = last is Timestamp ? last.toDate() : items.lastOrNull?.at;
      }
      return _Page(items, next);
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }

  @override
  Future<WeightReading?> latest() async =>
      (await history(limit: 1)).items.firstOrNull;

  @override
  Future<WeightReading?> add(WeightReading r) async {
    if (!r.isValid) throw const AppException('v_weight');
    try {
      final ref = _weights().doc(weightDocId(r));
      if ((await ref.get()).exists) return null;
      await ref.set(<String, Object?>{
        ...weightToData(r),
        'createdAt': FieldValue.serverTimestamp(),
      });
      return r.withId(ref.id);
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }
}
