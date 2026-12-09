// Changing the patient's email at once through the backend: EmailChangeService (HTTP) and
// AuthSession.changeEmail, with hand-written fakes of Firebase Auth and Firestore and the
// http package's own MockClient (no extra package).
import 'dart:convert';

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/auth.dart';
import 'package:patient_interface/email_change.dart';
import 'package:patient_interface/models.dart';

class FakeUser implements User {
  FakeUser({required this.uid, required this.email});
  @override
  final String uid;
  @override
  String? email;

  @override
  Future<String> getIdToken([bool forceRefresh = false]) async => 'id-$uid';

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _NoCredential implements UserCredential {
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class FakeAuth implements FirebaseAuth {
  @override
  User? currentUser;
  final customTokens = <String>[];
  bool failCustomToken = false;

  @override
  Stream<User?> authStateChanges() => Stream.value(currentUser);

  @override
  Future<UserCredential> signInWithCustomToken(String token) async {
    customTokens.add(token);
    if (failCustomToken) {
      throw FirebaseAuthException(code: 'invalid-custom-token');
    }
    return _NoCredential();
  }

  @override
  Future<void> signOut() async => currentUser = null;

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

/// `users/{uid}` documents in memory.
class FakeDb implements FirebaseFirestore {
  final docs = <String, Map<String, dynamic>>{};
  final updates = <Map<Object, Object?>>[];

  @override
  CollectionReference<Map<String, dynamic>> collection(String path) =>
      _Collection(this, path);

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

// Test-only fake; Firestore marks this @sealed so apps do not subclass it in production code.
// ignore: subtype_of_sealed_class
class _Collection implements CollectionReference<Map<String, dynamic>> {
  _Collection(this.db, this.path);
  final FakeDb db;
  @override
  final String path;

  @override
  DocumentReference<Map<String, dynamic>> doc([String? id]) =>
      _Doc(db, '$path/$id');

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

// Test-only fake; Firestore marks this @sealed so apps do not subclass it in production code.
// ignore: subtype_of_sealed_class
class _Doc implements DocumentReference<Map<String, dynamic>> {
  _Doc(this.db, this.path);
  final FakeDb db;
  @override
  final String path;

  @override
  Future<DocumentSnapshot<Map<String, dynamic>>> get([
    GetOptions? options,
  ]) async => _Snapshot(db.docs[path]);

  @override
  Future<void> set(Map<String, dynamic> data, [SetOptions? options]) async =>
      db.docs[path] = {...data};

  @override
  Future<void> update(Map<Object, Object?> data) async {
    db.updates.add(data);
    db.docs[path] = {
      ...db.docs[path]!,
      for (final e in data.entries) '${e.key}': e.value,
    };
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

// Test-only fake; Firestore marks this @sealed so apps do not subclass it in production code.
// ignore: subtype_of_sealed_class
class _Snapshot implements DocumentSnapshot<Map<String, dynamic>> {
  _Snapshot(this._data);
  final Map<String, dynamic>? _data;
  @override
  Map<String, dynamic>? data() => _data;
  @override
  bool get exists => _data != null;
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

/// The backend, answering [status] with [body]; remembers the requests.
class Backend {
  Backend(this.status, [this.body = const {}]);
  int status;
  Object body;
  final requests = <http.Request>[];
  late final client = MockClient((r) async {
    requests.add(r);
    return http.Response(jsonEncode(body), status);
  });
  EmailChangeService service({Future<String?> Function()? idToken}) =>
      EmailChangeService(
        idToken: idToken ?? () async => 'id-p1',
        client: client,
        baseUrl: 'http://dms.test/api/v1',
      );
}

Future<AuthSession> signedIn(FakeAuth auth, FakeDb db) async {
  auth.currentUser = FakeUser(uid: 'p1', email: 'patient1@example.com');
  db.docs['users/p1'] = {
    'role': 'patient',
    'email': 'patient1@example.com',
    'fullName': 'Patient One',
    'phone': '0599000000',
    'diabetesType': 'type2',
  };
  final session = AuthSession(auth: auth, firestore: db);
  await session.restore();
  return session;
}

Matcher failsWith(String key) =>
    throwsA(isA<AppException>().having((e) => e.key, 'key', key));

void main() {
  group('EmailChangeService', () {
    test(
      'PUT /me/email with the ID token; answers the email and a token',
      () async {
        final b = Backend(200, {
          'email': 'riham@example.com',
          'token': 'custom-p1',
        });
        final r = await b.service().change('riham@example.com');
        expect(r.email, 'riham@example.com');
        expect(r.token, 'custom-p1');
        final req = b.requests.single;
        expect(req.method, 'PUT');
        expect(req.url.toString(), 'http://dms.test/api/v1/me/email');
        expect(req.headers['Authorization'], 'Bearer id-p1');
        expect(jsonDecode(req.body), {'email': 'riham@example.com'});
      },
    );

    for (final (status, body, key) in [
      (
        401,
        <String, Object>{'detail': 'Invalid or expired token'},
        'session_expired',
      ),
      (409, {'detail': 'email_in_use'}, 'err_email_taken'),
      (409, {'detail': 'email_caregiver'}, 'err_email_caregiver'),
      (422, {'detail': []}, 'v_email'),
      (403, {'detail': 'Patients only'}, 'error_generic'),
      (503, {'detail': 'Could not save the new email'}, 'error_server'),
    ]) {
      test('$status ${body['detail']} -> $key', () async {
        await expectLater(
          Backend(status, body).service().change('riham@example.com'),
          failsWith(key),
        );
      });
    }

    test('an answer without a token is an error', () async {
      final b = Backend(200, {'email': 'riham@example.com'});
      await expectLater(
        b.service().change('riham@example.com'),
        failsWith('error_generic'),
      );
    });

    test('no connection -> error_network', () async {
      final s = EmailChangeService(
        idToken: () async => 'id-p1',
        client: MockClient((_) async => throw http.ClientException('offline')),
        baseUrl: 'http://dms.test/api/v1',
      );
      await expectLater(
        s.change('riham@example.com'),
        failsWith('error_network'),
      );
    });

    test('signed out -> session_expired, nothing sent', () async {
      final b = Backend(200);
      await expectLater(
        b.service(idToken: () async => null).change('riham@example.com'),
        failsWith('session_expired'),
      );
      expect(b.requests, isEmpty);
    });

    test('the email check matches the backend\'s', () {
      for (final ok in ['riham@example.com', 'a.b+c@x.co']) {
        expect(kEmailPattern.hasMatch(ok), isTrue, reason: ok);
      }
      for (final bad in [
        'riham',
        'riham@',
        '@x.co',
        'r h@x.co',
        'a/b@x.co',
        'riham@example',
      ]) {
        expect(kEmailPattern.hasMatch(bad), isFalse, reason: bad);
      }
    });
  });

  group('AuthSession.changeEmail', () {
    test(
      'changes the email at once and keeps the session with the custom token',
      () async {
        final auth = FakeAuth(), db = FakeDb();
        final session = await signedIn(auth, db);
        final b = Backend(200, {
          'email': 'riham@example.com',
          'token': 'custom-p1',
        });
        await session.changeEmail('riham@example.com', service: b.service());
        expect(session.user!.email, 'riham@example.com');
        expect(session.user!.fullName, 'Patient One');
        expect(session.user!.phone, '0599000000');
        expect(session.status, AuthStatus.signedIn);
        expect(auth.customTokens, ['custom-p1']);
        expect(
          db.updates,
          isEmpty,
        ); // the backend wrote the profile, not the app
      },
    );

    test('a refusal keeps the old email and signs nobody in again', () async {
      final auth = FakeAuth(), db = FakeDb();
      final session = await signedIn(auth, db);
      final b = Backend(409, {'detail': 'email_in_use'});
      await expectLater(
        session.changeEmail('other@example.com', service: b.service()),
        failsWith('err_email_taken'),
      );
      expect(session.user!.email, 'patient1@example.com');
      expect(auth.customTokens, isEmpty);
    });

    test(
      'a failed custom-token sign-in still shows the changed email',
      () async {
        final auth = FakeAuth()..failCustomToken = true;
        final db = FakeDb();
        final session = await signedIn(auth, db);
        final b = Backend(200, {
          'email': 'riham@example.com',
          'token': 'custom-p1',
        });
        await session.changeEmail('riham@example.com', service: b.service());
        expect(session.user!.email, 'riham@example.com');
        expect(session.status, AuthStatus.signedIn);
      },
    );
  });

  test('saving name and phone never writes the email', () async {
    final auth = FakeAuth(), db = FakeDb();
    final session = await signedIn(auth, db);
    session.updateUser(
      const AppUser(
        id: 'p1',
        role: 'patient',
        email: 'patient1@example.com',
        fullName: 'Patient Renamed',
        phone: '0599111111',
      ),
    );
    await Future<void>.delayed(Duration.zero);
    expect(db.updates.single.containsKey('email'), isFalse);
    expect(db.docs['users/p1']!['fullName'], 'Patient Renamed');
    expect(db.docs['users/p1']!['phone'], '0599111111');
  });
}
