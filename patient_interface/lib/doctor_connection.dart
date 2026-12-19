/// Whether the patient is connected to their doctor, read from the conversation.
///
/// The backend marks the conversation `unlinkedAt` when the patient unlinks (`POST /me/doctor/unlink`) and sets it
/// back to null when the patient links again (the same conversation is reused). Only a real [Timestamp] means
/// "unlinked"; a missing field and null both mean "linked". The conversation is the one [findConversation] picks,
/// so this agrees with what the chat, prescriptions and instructions show. The Firestore rules let the patient read
/// it; nothing here writes.
library;

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';

import 'app_error.dart';
import 'firestore_conversation.dart';

/// none: never linked (no conversation). linked: the doctor's link is active. unlinked: the patient unlinked; the
/// conversation stays readable as history.
enum DoctorConnection { none, linked, unlinked }

/// Whether [conversation] (its stored fields) was unlinked by the patient: only a real timestamp counts.
bool isUnlinkedConversation(Map<String, dynamic>? conversation) =>
    conversation?['unlinkedAt'] is Timestamp;

/// The connection a conversation stands for; [DoctorConnection.none] without one.
DoctorConnection connectionOf(Map<String, dynamic>? conversation) =>
    conversation == null
    ? DoctorConnection.none
    : isUnlinkedConversation(conversation)
    ? DoctorConnection.unlinked
    : DoctorConnection.linked;

/// Reads the patient's connection (an interface, so tests use a fake).
abstract class DoctorConnectionApi {
  /// Failures are thrown as [AppException]s.
  Future<DoctorConnection> current();
}

/// The connection from Firestore: the signed-in patient's conversation.
class FirestoreDoctorConnection implements DoctorConnectionApi {
  FirestoreDoctorConnection({FirebaseFirestore? firestore, String? Function()? uid})
    : _firestore = firestore,
      _uid = uid ?? (() => FirebaseAuth.instance.currentUser?.uid);

  final FirebaseFirestore? _firestore;
  final String? Function() _uid;

  @override
  Future<DoctorConnection> current() async {
    try {
      final me = _uid();
      if (me == null) throw const AppException('session_expired');
      final db = _firestore ?? FirebaseFirestore.instance;
      final conversation = await findConversation(db, me);
      return connectionOf((await conversation.get()).data());
    } on AppException catch (e) {
      if (e.key == 'chat_no_doctor') return DoctorConnection.none;
      rethrow;
    } catch (e) {
      throw AppException.of(e);
    }
  }
}
