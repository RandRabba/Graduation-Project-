/// Finds the conversation the signed-in patient shares with their doctor.
///
/// `conversations/{doctorUid}_{patientUid}` is made by the backend when the patient links with a doctor. The
/// doctor's instructions and prescriptions are stored inside it, so the patient finds them through it (see
/// `firebase/README.md`). The chat has its own copy of this lookup in `firestore_chat.dart`.
library;

import 'package:cloud_firestore/cloud_firestore.dart';

import 'app_error.dart';

/// Index of the newest conversation among [conversations] (the patient linked more than once), by `createdAt`.
/// A conversation without a time is the oldest. [conversations] must not be empty.
int newestConversationIndex(List<Map<String, dynamic>> conversations) {
  var newest = 0;
  for (var i = 1; i < conversations.length; i++) {
    final a = conversations[i]['createdAt'], b = conversations[newest]['createdAt'];
    if (a is Timestamp && (b is! Timestamp || a.compareTo(b) > 0)) newest = i;
  }
  return newest;
}

/// The patient's conversation. Throws `chat_no_doctor` when the patient is not linked to a doctor yet.
Future<DocumentReference<Map<String, dynamic>>> findConversation(
  FirebaseFirestore db,
  String patientUid,
) async {
  final snap = await db
      .collection('conversations')
      .where('patientUid', isEqualTo: patientUid)
      .limit(10)
      .get();
  if (snap.docs.isEmpty) throw const AppException('chat_no_doctor');
  final i = newestConversationIndex([for (final d in snap.docs) d.data()]);
  return snap.docs[i].reference;
}
