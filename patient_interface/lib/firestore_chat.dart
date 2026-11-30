/// The chat with the doctor, stored in Firestore.
///
/// `conversations/{doctorUid}_{patientUid}` is made by the backend when the patient links with a
/// doctor (see `link_codes` in `backend/`); it holds the doctor's name. The messages are in
/// `conversations/{id}/messages`: the doctor's are written by the backend (the dashboard), the
/// patient's by this app. The permissions are in `firebase/firestore.rules`: the patient reads
/// the conversation and writes their own messages while linked, nothing else.
///
/// The screen polls (`since`), so a listener is not needed.
library;

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';

import 'app_error.dart';
import 'models.dart';
import 'repositories.dart';

/// The most characters of a message; `firestore.rules` and the backend use the same limit.
const kMaxChatText = 2000;

/// The fields of the `messages` document the patient writes. `firestore.rules` accepts exactly
/// these keys, so adding one here without changing the rules makes every message fail.
const chatMessageKeys = {'senderRole', 'senderUid', 'text', 'createdAt'};

/// The message the patient sends, as stored. The time is the server's, never the phone's.
Map<String, Object?> chatMessageToData(String uid, String text) => <String, Object?>{
  'senderRole': 'patient',
  'senderUid': uid,
  'text': text.trim(),
  'createdAt': FieldValue.serverTimestamp(),
};

/// A stored message, or null when the document is incomplete (no text, no time, unknown sender).
ChatMessage? chatMessageFromData(String id, Map<String, dynamic> d) {
  final role = d['senderRole'];
  final text = d['text'];
  final time = d['createdAt'];
  if ((role != 'doctor' && role != 'patient') ||
      text is! String ||
      text.trim().isEmpty ||
      time is! Timestamp) {
    return null;
  }
  final at = time.toDate();
  return ChatMessage(
    id: id,
    senderRole: role as String,
    text: text,
    at: at,
    createdAt: utcIso(at),
  );
}

/// The doctor of a conversation. Only the name is stored there.
Person doctorFromConversation(Map<String, dynamic> d) {
  final name = d['doctorName'];
  return Person(
    id: d['doctorUid'] is String ? d['doctorUid'] as String : '',
    fullName: name is String && name.trim().isNotEmpty ? name.trim() : 'Doctor',
    email: '',
  );
}

class _ChatPaymentRequired implements PaymentRequired {
  const _ChatPaymentRequired();
  @override
  PaidFeature get feature => PaidFeature.doctorChat;
}

class _Page<T> implements Paged<T> {
  _Page(this.items, this.nextBefore);

  @override
  final List<T> items;

  @override
  final DateTime? nextBefore;
}

/// The signed-in patient's conversation with their doctor. Like every call of
/// [DoctorChatRepository] it throws [PaymentRequired] while the chat is not unlocked.
class FirestoreDoctorChatRepository implements DoctorChatRepository {
  FirestoreDoctorChatRepository(
    this._entitlements, {
    FirebaseFirestore? firestore,
    String? Function()? uid,
  }) : _firestore = firestore,
       _uid = uid ?? (() => FirebaseAuth.instance.currentUser?.uid);

  final EntitlementRepository _entitlements;
  final FirebaseFirestore? _firestore;
  final String? Function() _uid;

  FirebaseFirestore get _db => _firestore ?? FirebaseFirestore.instance;

  // The conversation found for [_foundFor]; forgotten when another patient signs in.
  DocumentReference<Map<String, dynamic>>? _found;
  String? _foundFor;

  // Newest time seen by history/since (not by send), so polling does not read the last message
  // again every time, and never skips a message that arrived before the one just sent.
  Timestamp? _newest;

  String get _me {
    final id = _uid();
    if (id == null) throw const AppException('error_generic');
    return id;
  }

  Future<void> _check() async {
    if (!await _entitlements.hasAccess(PaidFeature.doctorChat)) {
      throw const _ChatPaymentRequired();
    }
  }

  /// The patient's conversation (the newest one if there are several). Throws
  /// `chat_no_doctor` when the patient is not linked to a doctor yet.
  Future<QueryDocumentSnapshot<Map<String, dynamic>>> _lookUp() async {
    final me = _me;
    final snap = await _db
        .collection('conversations')
        .where('patientUid', isEqualTo: me)
        .limit(10)
        .get();
    if (snap.docs.isEmpty) throw const AppException('chat_no_doctor');
    final docs = [...snap.docs]
      ..sort((a, b) {
        final x = a.data()['createdAt'], y = b.data()['createdAt'];
        if (x is! Timestamp) return y is Timestamp ? 1 : 0;
        if (y is! Timestamp) return -1;
        return y.compareTo(x);
      });
    if (_foundFor != me || _found?.id != docs.first.id) _newest = null;
    _found = docs.first.reference;
    _foundFor = me;
    return docs.first;
  }

  Future<DocumentReference<Map<String, dynamic>>> _conversation() async {
    if (_found != null && _foundFor == _me) return _found!;
    return (await _lookUp()).reference;
  }

  CollectionReference<Map<String, dynamic>> _messages(
    DocumentReference<Map<String, dynamic>> conversation,
  ) => conversation.collection('messages');

  void _seen(Timestamp t) {
    final n = _newest;
    if (n == null || t.compareTo(n) > 0) _newest = t;
  }

  List<ChatMessage> _parse(QuerySnapshot<Map<String, dynamic>> snap) {
    final out = <ChatMessage>[];
    for (final d in snap.docs) {
      final m = chatMessageFromData(d.id, d.data());
      if (m == null) continue;
      _seen(d.data()['createdAt'] as Timestamp);
      out.add(m);
    }
    return out;
  }

  @override
  Future<Person> doctor() async {
    try {
      // Looked up again each time the chat opens, in case the patient linked a doctor since.
      return doctorFromConversation((await _lookUp()).data());
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }

  @override
  Future<Paged<ChatMessage>> history({int limit = 50, DateTime? before}) async {
    await _check();
    try {
      Query<Map<String, dynamic>> q = _messages(
        await _conversation(),
      ).orderBy('createdAt', descending: true);
      if (before != null) {
        q = q.where('createdAt', isLessThan: Timestamp.fromDate(before));
      }
      final snap = await q.limit(limit).get();
      final items = _parse(snap);
      final more = snap.docs.length == limit && items.isNotEmpty;
      return _Page(items, more ? items.last.at : null);
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }

  @override
  Future<List<ChatMessage>> since(DateTime after) async {
    await _check();
    try {
      final newest = _newest;
      final from =
          newest != null &&
              newest.toDate().millisecondsSinceEpoch >=
                  after.millisecondsSinceEpoch
          ? newest
          : Timestamp.fromDate(after);
      final snap = await _messages(await _conversation())
          .where('createdAt', isGreaterThan: from)
          .orderBy('createdAt')
          .get();
      return _parse(snap);
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }

  @override
  Future<ChatMessage> send(String text) async {
    await _check();
    final body = text.trim();
    if (body.isEmpty || body.runes.length > kMaxChatText) {
      throw const AppException('error_generic');
    }
    try {
      final ref = _messages(await _conversation()).doc();
      await ref.set(chatMessageToData(_me, body));
      // read back, to get the time the server gave the message
      final stored = await ref.get();
      final m = chatMessageFromData(stored.id, stored.data() ?? const {});
      if (m == null) throw const AppException('error_generic');
      return m;
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }

  @override
  Future<bool> hasUnread() async {
    await _check();
    try {
      final conversation = await _conversation();
      final readAt = (await conversation.get()).data()?['patientReadAt'];
      final last = await _messages(
        conversation,
      ).orderBy('createdAt', descending: true).limit(1).get();
      if (last.docs.isEmpty) return false;
      final d = last.docs.first.data();
      final t = d['createdAt'];
      if (d['senderRole'] != 'doctor' || t is! Timestamp) return false;
      return readAt is! Timestamp || t.compareTo(readAt) > 0;
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }

  @override
  Future<void> markRead() async {
    await _check();
    try {
      await (await _conversation()).update(<String, Object?>{
        'patientReadAt': FieldValue.serverTimestamp(),
      });
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }
}
