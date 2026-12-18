import 'dart:async';

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/foundation.dart';

import 'app_error.dart';
import 'email_change.dart';
import 'models.dart';

enum AuthStatus { unknown, signedOut, signedIn }

/// The signed-in patient, backed by Firebase Authentication (who you are) and
/// the Firestore document `users/{uid}` (your profile).
///
/// Data layout and permissions: see `firebase/README.md` and
/// `firebase/firestore.rules` at the root of the repository.
class AuthSession extends ChangeNotifier {
  AuthSession({FirebaseAuth? auth, FirebaseFirestore? firestore})
    : _authOverride = auth,
      _dbOverride = firestore;

  // Resolved on first use so tests can build the session without Firebase.
  final FirebaseAuth? _authOverride;
  final FirebaseFirestore? _dbOverride;
  FirebaseAuth get _auth => _authOverride ?? FirebaseAuth.instance;
  FirebaseFirestore get _db => _dbOverride ?? FirebaseFirestore.instance;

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
    expired = false;
    _set(AuthStatus.signedIn);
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

  /// Emails the patient a link to choose a new password (Firebase Authentication sends it).
  /// An address with no account answers the same as one with an account, so the form cannot be
  /// used to find out who has an account.
  Future<void> sendPasswordReset(String email) async {
    try {
      await _auth.sendPasswordResetEmail(email: email.trim());
    } on FirebaseAuthException catch (e) {
      if (e.code == 'user-not-found') return;
      if (e.code == 'invalid-email') throw const AppException('v_email');
      throw AppException.of(e);
    } catch (e) {
      throw AppException.of(e);
    }
  }

  /// Changes the password of the signed-in patient. Firebase asks for a recent sign-in first,
  /// so the current password is checked, and only then is the new one set: a wrong current
  /// password changes nothing. Throws an [AppException].
  Future<void> changePassword({
    required String current,
    required String next,
  }) async {
    final u = _auth.currentUser;
    final mail = u?.email;
    if (u == null || mail == null) throw const AppException('error_generic');
    try {
      await u.reauthenticateWithCredential(
        EmailAuthProvider.credential(email: mail, password: current),
      );
      await u.updatePassword(next);
    } on FirebaseAuthException catch (e) {
      if (e.code == 'wrong-password' || e.code == 'invalid-credential') {
        throw const AppException('err_cur_pw');
      }
      throw AppException.of(e);
    } catch (e) {
      throw AppException.of(e);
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

  /// Runs at sign-out while the ID token is still valid (main.dart: this device stops getting the patient's push
  /// notifications). Kept short: it only starts the work, it does not wait for the network.
  Future<void> Function()? beforeSignOut;

  Future<void> signOut({bool expired = false}) async {
    final hook = beforeSignOut;
    if (hook != null && status == AuthStatus.signedIn) {
      try {
        await hook().timeout(const Duration(seconds: 3));
      } catch (_) {}
    }
    this.expired = expired;
    user = null;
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
