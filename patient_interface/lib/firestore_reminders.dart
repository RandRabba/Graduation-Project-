/// The patient's own reminders, stored in Firestore.
///
/// One document per reminder in `patients/{uid}/reminders`, named by Firestore. Only the
/// patient writes there (`firebase/firestore.rules`); a linked caregiver may read them.
/// Phase 1 covers the patient's personal reminders: every document this app creates has
/// `source: 'patient'` and no `assignedBy`.
library;

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';

import 'app_error.dart';
import 'models.dart';
import 'repositories.dart';

/// Most reminders read at once; a patient keeps a handful.
const kReminderListLimit = 500;

/// The fields of [r] the patient can change: written on create and on every edit.
/// `source`, `assignedBy` and `createdAt` are written only when the document is created.
Map<String, dynamic> reminderEditableData(Reminder r) => {
  'title': r.title,
  'description': r.description,
  'category': r.category,
  'dueAt': Timestamp.fromDate(r.dueAt),
  'repeat': r.repeat.name,
  'enabled': r.enabled,
  'completed': r.completed,
};

/// The whole document for a new personal reminder.
Map<String, dynamic> newReminderData(Reminder r) => {
  ...reminderEditableData(r),
  'source': 'patient',
  'assignedBy': null,
  'createdAt': FieldValue.serverTimestamp(),
  'updatedAt': FieldValue.serverTimestamp(),
};

/// The stored reminder [id], or null when the document is missing its title or time.
Reminder? reminderFromData(String id, Map<String, dynamic>? d) {
  if (d == null) return null;
  final title = d['title'];
  final due = d['dueAt'];
  if (title is! String || title.trim().isEmpty || due is! Timestamp) {
    return null;
  }
  final repeat = d['repeat'];
  final description = d['description'];
  final category = d['category'];
  final assignedBy = d['assignedBy'];
  return Reminder(
    id: id,
    title: title,
    description: description is String ? description : '',
    category: category is String && category.isNotEmpty ? category : 'general',
    dueAt: due.toDate(),
    repeat: ReminderRepeat.values.firstWhere(
      (x) => x.name == repeat,
      orElse: () => ReminderRepeat.none,
    ),
    enabled: d['enabled'] != false,
    completed: d['completed'] == true,
    assignedBy: assignedBy is String && assignedBy.isNotEmpty
        ? assignedBy
        : null,
  );
}

/// The reminders of the signed-in patient.
class FirestoreReminderRepository implements ReminderRepository {
  FirestoreReminderRepository({
    FirebaseFirestore? firestore,
    String? Function()? uid,
  }) : _firestore = firestore,
       _uid = uid ?? (() => FirebaseAuth.instance.currentUser?.uid);

  final FirebaseFirestore? _firestore;
  final String? Function() _uid;

  FirebaseFirestore get _db => _firestore ?? FirebaseFirestore.instance;

  /// Resolved when a call starts, so a call never moves to another account half-way.
  CollectionReference<Map<String, dynamic>> _reminders() {
    final me = _uid();
    if (me == null) throw const AppException('session_expired');
    return _db.collection('patients').doc(me).collection('reminders');
  }

  @override
  Future<List<Reminder>> list() async {
    try {
      final snap = await _reminders()
          .orderBy('dueAt')
          .limit(kReminderListLimit)
          .get();
      return [for (final d in snap.docs) ?reminderFromData(d.id, d.data())];
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }

  @override
  Future<Reminder> save(Reminder r) async {
    try {
      final col = _reminders();
      final id = r.id;
      if (id == null) {
        final ref = col.doc();
        await ref.set(newReminderData(r));
        return r.copyWith(id: ref.id);
      }
      await col.doc(id).update({
        ...reminderEditableData(r),
        'updatedAt': FieldValue.serverTimestamp(),
      });
      return r;
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }

  @override
  Future<Reminder> setEnabled(String id, bool enabled) async {
    try {
      final ref = _reminders().doc(id);
      await ref.update({
        'enabled': enabled,
        'updatedAt': FieldValue.serverTimestamp(),
      });
      final saved = reminderFromData(id, (await ref.get()).data());
      if (saved == null) throw const AppException('error_generic');
      return saved;
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }

  @override
  Future<void> delete(String id) async {
    try {
      await _reminders().doc(id).delete();
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }
}
