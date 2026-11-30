/// The doses the patient marked as taken, stored in Firestore.
///
/// One document per dose in `patients/{uid}/doses`, named like the dose ([DoseSlot.key]), so marking a dose twice is
/// one record and un-marking it only changes `taken` to false. The patient writes them
/// (`firebase/firestore.rules` checks the shape); the backend reads them to tell the doctor which scheduled doses
/// were taken (`GET /patients/{id}/doses`).
library;

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';

import 'app_error.dart';
import 'doses.dart';
import 'models.dart';
import 'repositories.dart';

/// The dose log of the signed-in patient.
class FirestoreDoseRepository implements DoseRepository {
  FirestoreDoseRepository({
    FirebaseFirestore? firestore,
    String? Function()? uid,
  }) : _firestore = firestore,
       _uid = uid ?? (() => FirebaseAuth.instance.currentUser?.uid);

  final FirebaseFirestore? _firestore;
  final String? Function() _uid;

  FirebaseFirestore get _db => _firestore ?? FirebaseFirestore.instance;

  CollectionReference<Map<String, dynamic>> _doses() {
    final me = _uid();
    if (me == null) throw const AppException('error_generic');
    return _db.collection('patients').doc(me).collection('doses');
  }

  @override
  Future<Set<String>> takenOn(DateTime day) async {
    try {
      final snap = await _doses()
          .where('day', isEqualTo: doseDayText(day))
          .limit(200)
          .get();
      return {
        for (final d in snap.docs)
          ?takenKeyFromData(d.data()),
      };
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }

  @override
  Future<void> setTaken(DoseSlot slot, bool taken) async {
    try {
      await _doses().doc(slot.key).set({
        'versionId': slot.versionId,
        'day': slot.day,
        'time': slot.time,
        'taken': taken,
        'at': FieldValue.serverTimestamp(),
      });
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }
}
