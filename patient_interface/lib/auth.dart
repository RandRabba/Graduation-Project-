import 'dart:async';

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/foundation.dart';

import 'app_error.dart';
import 'email_change.dart';
import 'models.dart';
import 'time_zone_sync.dart';

enum AuthStatus { unknown, signedOut, signedIn }

/// The signed-in patient, backed by Firebase Authentication (who you are) and
/// the Firestore document `users/{uid}` (your profile).
///
/// Data layout and permissions: see `firebase/README.md` and
/// `firebase/firestore.rules` at the root of the repository.
class AuthSession extends ChangeNotifier {
  AuthSession({
    FirebaseAuth? auth,
    FirebaseFirestore? firestore,
    TimeZoneSync? timeZoneSync,
  }) : _authOverride = auth,
       _dbOverride = firestore,
       _timeZoneSyncOverride = timeZoneSync;

  // Resolved on first use so tests can build the session without Firebase.
  final FirebaseAuth? _authOverride;
  final FirebaseFirestore? _dbOverride;
  FirebaseAuth get _auth => _authOverride ?? FirebaseAuth.instance;
  FirebaseFirestore get _db => _dbOverride ?? FirebaseFirestore.instance;
  final TimeZoneSync? _timeZoneSyncOverride;
  late final TimeZoneSync _timeZoneSync =
      _timeZoneSyncOverride ?? TimeZoneSync.device(idToken);

  /// The IANA time zone saved in the profile (`users/{uid}.timeZone`), null when none is saved yet
  /// (the backend then uses its `Asia/Hebron` fallback). Kept equal to the phone's zone by
  /// [TimeZoneSync] after each sign-in.
  String? timeZone;

  /// The background time zone save of the last sign-in (tests wait for it).
  @visibleForTesting
  Future<void>? timeZoneSaved;

  AuthStatus status = AuthStatus.unknown;
  AppUser? user;

  /// True right after sign-up, so the app shows its guided tour once.
  bool showTour = false;

  /// Set when the session ended because it was no longer valid.
  bool expired = false;

  /// Set when a saved session couldn't be checked (e.g. offline at launch).
  AppException? restoreError;

  /// Reopens the saved session, if any.
  Future<void> restore() async {
    restoreError = null;
    User? current;
    try {
      // Firebase restores its own saved session; the first event carries it.
      current = await _auth.authStateChanges().first;
    } catch (_) {
      current = null;
    }
    if (current == null) return _set(AuthStatus.signedOut);
    try {
      await _enter(current);
    } catch (e) {
      final failure = AppException.of(e);
      if (failure.key == 'err_not_patient') return signOut();
      restoreError = failure; // keep the session; the splash offers a retry
      notifyListeners();
    }
  }

  Future<void> signIn(String email, String password) async {
    try {
      final cred = await _auth.signInWithEmailAndPassword(
        email: email.trim(),
        password: password,
      );
      final u = cred.user;
      if (u == null) throw const AppException('error_generic');
      await _enter(u);
    } catch (e) {
      throw AppException.of(e);
    }
  }

  Future<void> signUp({
    required String email,
    required String password,
    required String fullName,
    DateTime? dateOfBirth,
    String? diabetesType,
    String? phone,
  }) async {
    final mail = email.trim().toLowerCase();
    final User u;
    try {
      final cred = await _auth.createUserWithEmailAndPassword(
        email: mail,
        password: password,
      );
      final created = cred.user;
      if (created == null) throw const AppException('error_generic');
      u = created;
    } catch (e) {
      throw AppException.of(e);
    }
    try {
      await _db.collection('users').doc(u.uid).set(<String, Object?>{
        'role': 'patient',
        'email': mail,
        'fullName': fullName.trim(),
        'phone': phone ?? '',
        'diabetesType': diabetesType ?? '',
        'dateOfBirth': dateOfBirth == null ? '' : _dateText(dateOfBirth),
        'createdAt': FieldValue.serverTimestamp(),
      });
    } catch (e) {
      // Do not leave an account without a profile behind.
      try {
        await u.delete();
      } catch (_) {
        await _auth.signOut();
      }
      throw AppException.of(e);
    }
    showTour = true;
    try {
      await _enter(u);
    } catch (e) {
      showTour = false;
      throw AppException.of(e);
    }
  }

  /// Loads (or, for an account that has none yet, creates) the profile and
  /// opens the app. Signs out and throws `err_not_patient` for any other role.
  Future<void> _enter(User u) async {
    final ref = _db.collection('users').doc(u.uid);
    var data = (await ref.get()).data();
    if (data == null) {
      final mail = (u.email ?? '').toLowerCase();
      data = <String, Object?>{
        'role': 'patient',
        'email': mail,
        'fullName': '',
        'phone': '',
        'diabetesType': '',
        'dateOfBirth': '',
      };
      await ref.set(<String, Object?>{
        ...data,
        'createdAt': FieldValue.serverTimestamp(),
      });
    } else if (data['role'] != 'patient') {
      await _auth.signOut();
      throw const AppException('err_not_patient');
    }
    user = AppUser.fromDoc(u.uid, data);
    final saved = data['timeZone'];
    timeZone = saved is String && saved.isNotEmpty ? saved : null;
    expired = false;
    _set(AuthStatus.signedIn);
    timeZoneSaved = _saveTimeZone(u.uid);
  }

  /// Saves the phone's time zone when it differs from the profile's. In the background: the
  /// sign-in never waits for it or fails because of it.
  Future<void> _saveTimeZone(String uid) async {
    try {
      final now = await _timeZoneSync.sync(timeZone);
      if (user?.id == uid) timeZone = now; // still the same patient
    } catch (e) {
      debugPrint('Could not save the time zone: $e');
    }
  }

  /// A valid Firebase ID token for calling the DMS backend (Firebase renews it when it is about
  /// to expire); null when nobody is signed in.
  Future<String?> idToken() async {
    final u = _auth.currentUser;
    if (u == null) return null;
    return u.getIdToken();
  }

  /// Changes the sign-in email at once: the backend changes Firebase Authentication and
  /// the profile together, then the patient is signed in again with the custom token it
  /// answers, so the session goes on. Throws an [AppException], and nothing changes, when
  /// the backend refuses.
  Future<void> changeEmail(String email, {EmailChangeService? service}) async {
    final s = service ?? EmailChangeService(idToken: idToken);
    final EmailChangeResult result;
    try {
      result = await s.change(email);
    } finally {
      if (service == null) s.close();
    }
    final u = user;
    if (u != null) {
      user = AppUser(
        id: u.id,
        role: u.role,
        email: result.email,
        fullName: u.fullName,
        dateOfBirth: u.dateOfBirth,
        diabetesType: u.diabetesType,
        phone: u.phone,
        doctorId: u.doctorId,
      );
      notifyListeners();
    }
    try {
      await _auth.signInWithCustomToken(result.token);
    } catch (e) {
      // The email has changed already; the current session goes on until it ends by itself.
      debugPrint('Could not renew the session after the email change: $e');
    }
  }

  /// Replace the cached profile and save it. The role and the email are not
  /// written here: the email changes only through [changeEmail].
  void updateUser(AppUser u) {
    user = u;
    notifyListeners();
    final uid = _auth.currentUser?.uid;
    if (uid == null) return;
    unawaited(
      _db
          .collection('users')
          .doc(uid)
          .update(<String, Object?>{
            'fullName': u.fullName,
            'phone': u.phone ?? '',
            'diabetesType': u.diabetesType ?? '',
            'dateOfBirth': u.dateOfBirth == null
                ? ''
                : _dateText(u.dateOfBirth!),
          })
          .catchError((Object e) => debugPrint('Could not save profile: $e')),
    );
  }

  Future<void> signOut({bool expired = false}) async {
    this.expired = expired;
    user = null;
    timeZone = null;
    showTour = false;
    restoreError = null;
    _set(AuthStatus.signedOut);
    try {
      await _auth.signOut();
    } catch (_) {}
  }

  void _set(AuthStatus s) {
    status = s;
    notifyListeners();
  }

  static String _dateText(DateTime d) =>
      '${d.year.toString().padLeft(4, '0')}-'
      '${d.month.toString().padLeft(2, '0')}-'
      '${d.day.toString().padLeft(2, '0')}';
}
