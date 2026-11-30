/// The doctor's medical instructions, stored in Firestore.
///
/// They are in `conversations/{doctorUid}_{patientUid}/instructions`, next to the chat messages.
/// The doctor writes them from the dashboard (through the backend); the patient only reads them
/// (`firebase/firestore.rules` gives the patient no write there). Not behind the paid chat.
library;

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';

import 'app_error.dart';
import 'firestore_conversation.dart';
import 'models.dart';
import 'repositories.dart';

/// The most instructions the app loads at once (the newest ones).
const kMaxInstructions = 100;

/// A stored instruction, or null when the document is incomplete (no text or no time).
DoctorInstruction? instructionFromData(String id, Map<String, dynamic> d) {
  final text = d['text'];
  final time = d['createdAt'];
  if (text is! String || text.trim().isEmpty || time is! Timestamp) return null;
  return DoctorInstruction(id: id, text: text.trim(), at: time.toDate());
}

/// [items] newest first.
List<DoctorInstruction> sortedInstructions(Iterable<DoctorInstruction> items) =>
    [...items]..sort((a, b) => b.at.compareTo(a.at));

/// The instructions of the doctor the signed-in patient is linked to.
class FirestoreDoctorInstructionRepository
    implements DoctorInstructionRepository {
  FirestoreDoctorInstructionRepository({
    FirebaseFirestore? firestore,
    String? Function()? uid,
  }) : _firestore = firestore,
       _uid = uid ?? (() => FirebaseAuth.instance.currentUser?.uid);

  final FirebaseFirestore? _firestore;
  final String? Function() _uid;

  FirebaseFirestore get _db => _firestore ?? FirebaseFirestore.instance;

  @override
  Future<List<DoctorInstruction>> list() async {
    final me = _uid();
    if (me == null) throw const AppException('error_generic');
    try {
      final snap = await (await findConversation(_db, me))
          .collection('instructions')
          .orderBy('createdAt', descending: true)
          .limit(kMaxInstructions)
          .get();
      final out = <DoctorInstruction>[];
      for (final d in snap.docs) {
        final i = instructionFromData(d.id, d.data());
        if (i != null) out.add(i);
      }
      return sortedInstructions(out);
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }
}
