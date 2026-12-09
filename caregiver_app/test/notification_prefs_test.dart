// The caregiver's notification choices: stored per caregiver in their own
// users/{uid} document with Firebase, in memory in the demo. Hand-written fakes
// of Firebase Auth and Firestore (no extra package).
import 'dart:async';

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:caregiver_app/caregiver/caregiver.dart';
import 'package:caregiver_app/caregiver/utils/formatters.dart' show MockClock;

// ---- Fakes ---------------------------------------------------------------------

class FakeUser implements User {
  FakeUser(this.uid, this.email);
  @override
  final String uid;
  @override
  final String? email;
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class FakeAuth implements FirebaseAuth {
  @override
  User? currentUser;

  @override
  Stream<User?> authStateChanges() => Stream<User?>.value(currentUser);

  @override
  Future<void> signOut() async => currentUser = null;

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

/// Documents by path, in memory. Records every update; [failUpdates] makes
/// them fail the way an offline or refused write does.
class FakeDb implements FirebaseFirestore {
  final Map<String, Map<String, dynamic>> docs = <String, Map<String, dynamic>>{};
  final List<(String, Map<Object, Object?>)> updates = <(String, Map<Object, Object?>)>[];
  bool failUpdates = false;

  /// Held updates: each waits until the test completes it.
  Completer<void>? gate;

  @override
  CollectionReference<Map<String, dynamic>> collection(String path) => _Collection(this, path);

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
  DocumentReference<Map<String, dynamic>> doc([String? id]) => _Doc(db, '$path/$id');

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
  Future<DocumentSnapshot<Map<String, dynamic>>> get([GetOptions? options]) async =>
      _Snapshot(db.docs[path]);

  /// The invitation listener: no link, so the caregiver has "no linked patient".
  @override
  Stream<DocumentSnapshot<Map<String, dynamic>>> snapshots({
    bool includeMetadataChanges = false,
    ListenSource source = ListenSource.defaultSource,
  }) =>
      Stream<DocumentSnapshot<Map<String, dynamic>>>.value(_Snapshot(db.docs[path]));

  @override
  Future<void> set(Map<String, dynamic> data, [SetOptions? options]) async =>
      db.docs[path] = <String, dynamic>{...data};

  @override
  Future<void> update(Map<Object, Object?> data) async {
    db.updates.add((path, data));
    await db.gate?.future;
    if (db.failUpdates) {
      throw FirebaseException(plugin: 'cloud_firestore', code: 'unavailable');
    }
    final Map<String, dynamic> d = db.docs[path]!;
    for (final MapEntry<Object, Object?> e in data.entries) {
      // a dotted key is a field inside a map, as in Firestore
      final List<String> parts = '${e.key}'.split('.');
      Map<String, dynamic> target = d;
      for (final String p in parts.take(parts.length - 1)) {
        target = (target[p] ??= <String, dynamic>{}) as Map<String, dynamic>;
      }
      target[parts.last] = e.value;
    }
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

/// A demo repository that records what the controller asks it to store.
class _RecordingRepository extends MockCaregiverRepository {
  final List<Map<String, bool>> saved = <Map<String, bool>>[];

  @override
  Future<void> saveNotificationPrefs(Map<String, bool> prefs) {
    saved.add(Map<String, bool>.of(prefs));
    return super.saveNotificationPrefs(prefs);
  }
}

// ---- Helpers -------------------------------------------------------------------

const List<String> _switchable = <String>['high', 'low', 'rep', 'rem'];

Map<String, dynamic> caregiverDoc(String email, [Object? prefs]) => <String, dynamic>{
      'role': 'caregiver',
      'email': email,
      'fullName': '',
      'phone': '',
      if (prefs != null) 'notificationPrefs': prefs,
    };

void main() {
  group('notificationPrefsFrom', () {
    test('nothing stored: every choice on', () {
      for (final Object? stored in <Object?>[null, 'off', 3, <String>['rem']]) {
        expect(notificationPrefsFrom(stored), <String, bool>{
          'high': true,
          'low': true,
          'rep': true,
          'rem': true,
        }, reason: '$stored');
      }
    });

    test('a stored false is kept, a missing key or a non-bool value means on', () {
      expect(
        notificationPrefsFrom(<String, Object?>{
          'rem': false,
          'low': 'false',
          'rep': 0,
          'high': null,
          'crit': false,
          'other': false,
        }),
        <String, bool>{'high': true, 'low': true, 'rep': true, 'rem': false},
      );
    });
  });

  group('demo (mock) mode', () {
    test('setNotif stores the key and value it was given, in memory only', () {
      final _RecordingRepository repo = _RecordingRepository();
      final CaregiverController c = CaregiverController(repository: repo);
      addTearDown(c.dispose);

      c.setNotif('rem', false);
      expect(c.notifEnabled('rem'), isFalse);
      expect(repo.saved, <Map<String, bool>>[
        <String, bool>{'rem': false},
      ]);
      expect(repo.notificationPrefs['rem'], isFalse);

      c.setNotif('high', false);
      c.setNotif('high', true);
      expect(repo.saved.last, <String, bool>{'high': true});
      expect(c.notifEnabled('high'), isTrue);
      // no Firebase app exists in these tests: any Firebase call would have thrown
    });

    test("'crit' is always on and never stored", () {
      final _RecordingRepository repo = _RecordingRepository();
      final CaregiverController c = CaregiverController(repository: repo);
      addTearDown(c.dispose);

      c.setNotif('crit', false);
      expect(c.notifEnabled('crit'), isTrue);
      expect(repo.saved, isEmpty);
      expect(repo.notificationPrefs.containsKey('crit'), isFalse);
    });

    test('signOut puts every choice back on', () async {
      final CaregiverController c = CaregiverController();
      addTearDown(c.dispose);
      for (final String k in _switchable) {
        c.setNotif(k, false);
      }
      await c.signOut();
      for (final String k in _switchable) {
        expect(c.notifEnabled(k), isTrue, reason: k);
      }
    });
  });

  group('Firebase mode', () {
    late FakeAuth auth;
    late FakeDb db;
    late FirebaseCaregiverSession session;

    setUp(() {
      auth = FakeAuth();
      db = FakeDb();
      session = FirebaseCaregiverSession(auth: auth, firestore: db);
    });

    tearDown(() {
      session.dispose();
      MockClock.live = false;
    });

    Future<void> signInAs(String uid, String email) async {
      auth.currentUser = FakeUser(uid, email);
      expect(await session.restore(), isTrue);
    }

    test('loading: a stored false is kept, missing keys and non-bool values mean on', () async {
      db.docs['users/cgA'] = caregiverDoc('a@example.com', <String, Object?>{
        'rem': false,
        'low': 'no',
      });
      await signInAs('cgA', 'a@example.com');
      expect(session.notificationPrefs, <String, bool>{
        'high': true,
        'low': true,
        'rep': true,
        'rem': false,
      });
    });

    test('a profile without choices: every choice on', () async {
      db.docs['users/cgA'] = caregiverDoc('a@example.com');
      await signInAs('cgA', 'a@example.com');
      expect(session.notificationPrefs.values, everyElement(isTrue));
    });

    test('a save writes only notificationPrefs.<key> on the own profile', () async {
      db.docs['users/cgA'] = caregiverDoc('a@example.com');
      await signInAs('cgA', 'a@example.com');

      await session.saveNotificationPrefs(<String, bool>{'rem': false});
      final (String path, Map<Object, Object?> payload) = db.updates.single;
      expect(path, 'users/cgA');
      expect(payload, <Object, Object?>{'notificationPrefs.rem': false});
      expect(payload.keys, everyElement(startsWith('notificationPrefs.')));
      expect(db.docs['users/cgA']!['role'], 'caregiver');
      expect(db.docs['users/cgA']!['email'], 'a@example.com');
      expect(db.docs['users/cgA']!['notificationPrefs'], <String, dynamic>{'rem': false});
      expect(session.notificationPrefs['rem'], isFalse);
    });

    test('unknown keys and crit are never written', () async {
      db.docs['users/cgA'] = caregiverDoc('a@example.com');
      await signInAs('cgA', 'a@example.com');
      await session.saveNotificationPrefs(<String, bool>{'crit': false, 'role': false});
      expect(db.updates, isEmpty);
    });

    test('a failed save puts the previous value back and does not throw', () async {
      db.docs['users/cgA'] = caregiverDoc('a@example.com');
      await signInAs('cgA', 'a@example.com');
      db.failUpdates = true;
      db.gate = Completer<void>();
      var notified = 0;
      session.addListener(() => notified++);

      final Future<void> saving = session.saveNotificationPrefs(<String, bool>{'low': false});
      expect(session.notificationPrefs['low'], isFalse, reason: 'shown at once');
      db.gate!.complete();
      await saving;

      expect(session.notificationPrefs['low'], isTrue);
      expect(notified, 2, reason: 'once for the change, once for the revert');
    });

    test('through the controller: the switch moves, then comes back when the save fails',
        () async {
      db.docs['users/cgA'] = caregiverDoc('a@example.com');
      await signInAs('cgA', 'a@example.com');
      final CaregiverController c = CaregiverController(
        repository: FirebaseCaregiverRepository(session),
        auth: session,
      );
      addTearDown(c.dispose);
      db.failUpdates = true;
      db.gate = Completer<void>();

      c.setNotif('rep', false);
      expect(c.notifEnabled('rep'), isFalse);
      db.gate!.complete();
      await pumpEventQueue();
      expect(c.notifEnabled('rep'), isTrue);
    });

    test('through the controller: the saved value is what a new session loads', () async {
      db.docs['users/cgA'] = caregiverDoc('a@example.com');
      await signInAs('cgA', 'a@example.com');
      final CaregiverController c = CaregiverController(
        repository: FirebaseCaregiverRepository(session),
        auth: session,
      );
      addTearDown(c.dispose);
      c.setNotif('rem', false);
      c.setNotif('crit', false);
      await pumpEventQueue();
      expect(db.updates.map(((String, Map<Object, Object?>) u) => u.$2), <Map<Object, Object?>>[
        <Object, Object?>{'notificationPrefs.rem': false},
      ]);

      // a page refresh: a new session reads the same document again
      final FirebaseCaregiverSession again = FirebaseCaregiverSession(auth: auth, firestore: db);
      addTearDown(again.dispose);
      expect(await again.restore(), isTrue);
      expect(again.notificationPrefs['rem'], isFalse);
      expect(again.notificationPrefs['high'], isTrue);
    });

    test("signOut resets the choices; caregiver B never sees A's", () async {
      db.docs['users/cgA'] = caregiverDoc('a@example.com', <String, Object?>{
        'high': false,
        'rem': false,
      });
      db.docs['users/cgB'] = caregiverDoc('b@example.com');
      final CaregiverController c = CaregiverController(
        repository: FirebaseCaregiverRepository(session),
        auth: session,
      );
      addTearDown(c.dispose);

      await signInAs('cgA', 'a@example.com');
      expect(c.notifEnabled('high'), isFalse);
      expect(c.notifEnabled('rem'), isFalse);

      await c.signOut();
      expect(session.notificationPrefs.values, everyElement(isTrue));
      for (final String k in _switchable) {
        expect(c.notifEnabled(k), isTrue, reason: k);
      }

      await signInAs('cgB', 'b@example.com');
      for (final String k in _switchable) {
        expect(c.notifEnabled(k), isTrue, reason: k);
      }
      expect(db.docs['users/cgA']!['notificationPrefs'], <String, Object?>{'high': false, 'rem': false});
    });

    test('a save that fails after sign-out does not bring the old choice back', () async {
      db.docs['users/cgA'] = caregiverDoc('a@example.com');
      await signInAs('cgA', 'a@example.com');
      db.failUpdates = true;
      db.gate = Completer<void>();

      final Future<void> saving = session.saveNotificationPrefs(<String, bool>{'high': false});
      await session.signOut();
      db.gate!.complete();
      await saving;
      expect(session.notificationPrefs.values, everyElement(isTrue));
    });

    test('signed out: nothing is written', () async {
      await session.saveNotificationPrefs(<String, bool>{'rem': false});
      expect(db.updates, isEmpty);
      expect(session.notificationPrefs['rem'], isTrue);
    });
  });
}
