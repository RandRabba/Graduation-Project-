// The Firebase data of the Caregiver module: the patient's reminders and the
// health reports built from the patient's readings. Hand-written fakes of Firebase
// Auth and Firestore (no extra package), the same way as notification_prefs_test.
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

/// Documents by full path (`patients/p1/reminders/r1`), in memory. A query
/// answers once with the documents of its collection, after the `where`,
/// `orderBy` and `limit` it was given.
class FakeDb implements FirebaseFirestore {
  final Map<String, Map<String, dynamic>> docs =
      <String, Map<String, dynamic>>{};

  /// The collections that were listened to, by path.
  final List<String> listened = <String>[];

  @override
  CollectionReference<Map<String, dynamic>> collection(String path) =>
      _Query(this, path);

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

// Test-only fake; Firestore marks this @sealed so apps do not subclass it in production code.
// ignore: subtype_of_sealed_class
class _Query implements CollectionReference<Map<String, dynamic>> {
  _Query(
    this.db,
    this.path, {
    this.orderField,
    this.descending = false,
    this.limitTo,
    this.whereField,
    this.whereEquals,
  });

  final FakeDb db;
  @override
  final String path;
  final String? orderField;
  final bool descending;
  final int? limitTo;
  final String? whereField;
  final Object? whereEquals;

  _Query _with({
    String? orderField,
    bool? descending,
    int? limitTo,
    String? whereField,
    Object? whereEquals,
  }) => _Query(
    db,
    path,
    orderField: orderField ?? this.orderField,
    descending: descending ?? this.descending,
    limitTo: limitTo ?? this.limitTo,
    whereField: whereField ?? this.whereField,
    whereEquals: whereEquals ?? this.whereEquals,
  );

  @override
  DocumentReference<Map<String, dynamic>> doc([String? id]) =>
      _Doc(db, '$path/$id');

  static Comparable<Object?> _key(Object? v) =>
      (v is Timestamp ? v.toDate() : v) as Comparable<Object?>;

  QuerySnapshot<Map<String, dynamic>> _answer() {
    final List<MapEntry<String, Map<String, dynamic>>> found = db.docs.entries
        .where((MapEntry<String, Map<String, dynamic>> e) {
          if (!e.key.startsWith('$path/')) return false;
          if (e.key.substring(path.length + 1).contains('/')) return false;
          return whereField == null || e.value[whereField] == whereEquals;
        })
        .toList();
    final String? field = orderField;
    if (field != null) {
      found.sort((
        MapEntry<String, Map<String, dynamic>> a,
        MapEntry<String, Map<String, dynamic>> b,
      ) {
        final int c = _key(a.value[field]).compareTo(_key(b.value[field]));
        return descending ? -c : c;
      });
    }
    final int? max = limitTo;
    final Iterable<MapEntry<String, Map<String, dynamic>>> cut = max == null
        ? found
        : found.take(max);
    return _QuerySnap(<QueryDocumentSnapshot<Map<String, dynamic>>>[
      for (final MapEntry<String, Map<String, dynamic>> e in cut)
        _QueryDoc(e.key.substring(path.length + 1), e.value),
    ]);
  }

  @override
  dynamic noSuchMethod(Invocation invocation) {
    if (invocation.memberName == #orderBy) {
      return _with(
        orderField: invocation.positionalArguments.first as String,
        descending: invocation.namedArguments[#descending] == true,
      );
    }
    if (invocation.memberName == #limit) {
      return _with(limitTo: invocation.positionalArguments.first as int);
    }
    if (invocation.memberName == #where) {
      return _with(
        whereField: invocation.positionalArguments.first as String,
        whereEquals: invocation.namedArguments[#isEqualTo],
      );
    }
    if (invocation.memberName == #snapshots) {
      db.listened.add(path);
      return Stream<QuerySnapshot<Map<String, dynamic>>>.value(_answer());
    }
    return super.noSuchMethod(invocation);
  }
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
  Stream<DocumentSnapshot<Map<String, dynamic>>> snapshots({
    bool includeMetadataChanges = false,
    ListenSource source = ListenSource.defaultSource,
  }) => Stream<DocumentSnapshot<Map<String, dynamic>>>.value(
    _Snapshot(db.docs[path]),
  );

  @override
  dynamic noSuchMethod(Invocation invocation) {
    if (invocation.memberName == #collection) {
      return _Query(db, '$path/${invocation.positionalArguments.first}');
    }
    return super.noSuchMethod(invocation);
  }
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

// Test-only fake; Firestore marks this @sealed so apps do not subclass it in production code.
// ignore: subtype_of_sealed_class
class _QueryDoc implements QueryDocumentSnapshot<Map<String, dynamic>> {
  _QueryDoc(this.id, this._data);
  @override
  final String id;
  final Map<String, dynamic> _data;
  @override
  Map<String, dynamic> data() => _data;
  @override
  bool get exists => true;
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

// Test-only fake; Firestore marks this @sealed so apps do not subclass it in production code.
// ignore: subtype_of_sealed_class
class _QuerySnap implements QuerySnapshot<Map<String, dynamic>> {
  _QuerySnap(this._docs);
  final List<QueryDocumentSnapshot<Map<String, dynamic>>> _docs;
  @override
  List<QueryDocumentSnapshot<Map<String, dynamic>>> get docs => _docs;
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

// ---- Helpers -------------------------------------------------------------------

Timestamp _ts(DateTime t) => Timestamp.fromDate(t);

Map<String, dynamic> _reminder(
  String title,
  DateTime dueAt, {
  String category = 'glucose',
  String repeat = 'none',
  bool enabled = true,
  bool completed = false,
}) => <String, dynamic>{
  'title': title,
  'description': '',
  'category': category,
  'dueAt': _ts(dueAt),
  'repeat': repeat,
  'enabled': enabled,
  'completed': completed,
  'source': 'patient',
  'assignedBy': null,
};

Map<String, dynamic> _reading(
  int value,
  DateTime at, {
  String source = 'manual',
}) => <String, dynamic>{
  'value': value,
  'at': _ts(at),
  'source': source,
  'createdAt': _ts(at),
};

void main() {
  late FakeAuth auth;
  late FakeDb db;
  late FirebaseCaregiverSession session;
  late FirebaseCaregiverRepository repo;

  final DateTime now = DateTime.now();
  final DateTime today = DateTime(now.year, now.month, now.day);

  setUp(() {
    auth = FakeAuth();
    db = FakeDb();
    session = FirebaseCaregiverSession(auth: auth, firestore: db);
    repo = FirebaseCaregiverRepository(session);
  });

  tearDown(() {
    session.dispose();
    MockClock.live = false;
  });

  /// Signs in as the caregiver a@example.com, linked to the patient pat1.
  Future<void> linkedCaregiver({required bool shares}) async {
    db.docs['users/cgA'] = <String, dynamic>{
      'role': 'caregiver',
      'email': 'a@example.com',
      'fullName': '',
      'phone': '',
    };
    db.docs['users/pat1'] = <String, dynamic>{
      'role': 'patient',
      'email': 'p@example.com',
      'fullName': 'Riham',
      'diabetesType': 'type1',
      'phone': '',
    };
    db.docs['links/a@example.com'] = <String, dynamic>{
      'status': 'active',
      'patientUid': 'pat1',
      'caregiverUid': 'cgA',
      'shareGlucose': shares,
    };
    auth.currentUser = FakeUser('cgA', 'a@example.com');
    expect(await session.restore(), isTrue);
    await pumpEventQueue();
  }

  group('reminders', () {
    test(
      'the reminders of the patient are read and shown with their status',
      () async {
        // built from the calendar day, so a clock change cannot move the hour
        final DateTime tomorrow = DateTime(
          today.year,
          today.month,
          today.day + 1,
          9,
        );
        final DateTime yesterday = DateTime(
          today.year,
          today.month,
          today.day - 1,
          8,
        );
        db.docs['patients/pat1/reminders/r1'] = _reminder(
          'Doctor visit',
          tomorrow,
          category: 'appointment',
        );
        db.docs['patients/pat1/reminders/r2'] = _reminder(
          'Missed check',
          yesterday,
        );
        db.docs['patients/pat1/reminders/r3'] = _reminder(
          'Morning check',
          DateTime(today.year, today.month, today.day - 20, 7),
          repeat: 'daily',
        );
        db.docs['patients/pat1/reminders/r4'] = _reminder(
          'Finished',
          tomorrow,
          completed: true,
        );
        db.docs['patients/pat1/reminders/r5'] = _reminder(
          'Switched off',
          tomorrow,
          enabled: false,
        );
        await linkedCaregiver(shares: true);

        final List<Reminder> list = repo.reminders(AccessLevel.extended);
        final Map<String, Reminder> byName = <String, Reminder>{
          for (final Reminder r in list) r.name.en: r,
        };
        expect(list, hasLength(5));
        expect(byName['Doctor visit']!.status, ReminderStatus.upcoming);
        expect(byName['Doctor visit']!.type, ReminderType.appointment);
        expect(byName['Doctor visit']!.repeat, ReminderRepeat.once);
        expect(byName['Doctor visit']!.time, '09:00');
        expect(byName['Missed check']!.status, ReminderStatus.missed);
        expect(byName['Morning check']!.status, ReminderStatus.upcoming);
        expect(byName['Morning check']!.repeat, ReminderRepeat.daily);
        expect(byName['Morning check']!.time, '07:00');
        expect(byName['Finished']!.status, ReminderStatus.done);
        expect(byName['Switched off']!.status, ReminderStatus.off);
        // upcoming first, then missed, done and off
        expect(list.last.status, ReminderStatus.off);
        expect(list[list.length - 2].status, ReminderStatus.done);
        expect(list[list.length - 3].status, ReminderStatus.missed);
      },
    );

    test('a document without a title or a time is left out', () async {
      db.docs['patients/pat1/reminders/ok'] = _reminder(
        'Real one',
        today.add(const Duration(days: 1)),
      );
      db.docs['patients/pat1/reminders/notitle'] = _reminder(
        '  ',
        today.add(const Duration(days: 1)),
      );
      db.docs['patients/pat1/reminders/notime'] = <String, dynamic>{
        'title': 'No time',
        'repeat': 'none',
      };
      db.docs['patients/pat1/reminders/wrongtime'] = <String, dynamic>{
        'title': 'x',
        'dueAt': 'tomorrow',
      };
      await linkedCaregiver(shares: true);

      expect(
        repo
            .reminders(AccessLevel.extended)
            .map((Reminder r) => r.name.en)
            .toList(),
        <String>['Real one'],
      );
    });

    test('only the reminders of the linked patient are read', () async {
      db.docs['patients/pat1/reminders/r1'] = _reminder(
        'Mine',
        today.add(const Duration(days: 1)),
      );
      db.docs['patients/someone-else/reminders/r2'] = _reminder(
        'Not mine',
        today.add(const Duration(days: 1)),
      );
      await linkedCaregiver(shares: true);

      expect(
        repo
            .reminders(AccessLevel.extended)
            .map((Reminder r) => r.name.en)
            .toList(),
        <String>['Mine'],
      );
      expect(db.listened, contains('patients/pat1/reminders'));
      expect(db.listened, isNot(contains('patients/someone-else/reminders')));
    });

    test(
      'while the patient does not share glucose, nothing is read and nothing is shown',
      () async {
        db.docs['patients/pat1/reminders/r1'] = _reminder(
          'Private',
          today.add(const Duration(days: 1)),
        );
        await linkedCaregiver(shares: false);

        expect(repo.reminders(AccessLevel.extended), isEmpty);
        expect(db.listened, isNot(contains('patients/pat1/reminders')));
      },
    );

    test('a patient without reminders: an empty list', () async {
      await linkedCaregiver(shares: true);
      expect(repo.reminders(AccessLevel.extended), isEmpty);
    });
  });

  group('reports', () {
    test('today is built from the readings of the patient', () async {
      db.docs['patients/pat1/readings/a'] = _reading(
        100,
        today.add(const Duration(minutes: 5)),
      );
      db.docs['patients/pat1/readings/b'] = _reading(
        200,
        today.add(const Duration(minutes: 10)),
      );
      db.docs['patients/pat1/readings/c'] = _reading(
        40,
        today.add(const Duration(minutes: 15)),
      );
      db.docs['patients/pat1/readings/d'] = _reading(
        110,
        today.subtract(const Duration(hours: 1)),
        source: 'simulator',
      );
      await linkedCaregiver(shares: true);

      final List<HealthReport> reports = repo.reports(
        AccessLevel.extended,
        ReportPeriod.daily,
      );
      expect(reports, hasLength(2));
      final HealthReport r = reports.first;
      expect(r.count, 3);
      expect(r.average, 113); // (100+200+40)/3
      expect(r.lowest, 40);
      expect(r.highest, 200);
      expect(r.inRange, 1);
      expect(r.high, 1);
      expect(r.critical, 1);
      expect(r.abnormal, 2);
      expect(
        reports[1].count,
        1,
        reason: 'a simulator reading counts like the chart does',
      );
      expect(repo.reportChart(AccessLevel.extended, r), isNotNull);
    });

    test('the critical alerts of the day are counted', () async {
      db.docs['patients/pat1/readings/c'] = _reading(
        40,
        today.add(const Duration(minutes: 15)),
      );
      db.docs['caregiverNotifications/n1'] = <String, dynamic>{
        'caregiverEmail': 'a@example.com',
        'kind': 'critical_low',
        'glucose': 40,
        'readingId': 'c',
        'readingAt': _ts(today.add(const Duration(minutes: 15))),
        'createdAt': _ts(today.add(const Duration(minutes: 16))),
        'read': false,
      };
      await linkedCaregiver(shares: true);

      expect(
        repo
            .reports(AccessLevel.extended, ReportPeriod.daily)
            .first
            .criticalAlerts,
        1,
      );
    });

    test(
      'while the patient does not share glucose there are no reports',
      () async {
        db.docs['patients/pat1/readings/a'] = _reading(
          100,
          today.add(const Duration(minutes: 5)),
        );
        await linkedCaregiver(shares: false);

        for (final ReportPeriod p in ReportPeriod.values) {
          expect(repo.reports(AccessLevel.extended, p), isEmpty);
        }
      },
    );

    test('without readings there are no reports', () async {
      await linkedCaregiver(shares: true);
      for (final ReportPeriod p in ReportPeriod.values) {
        expect(repo.reports(AccessLevel.extended, p), isEmpty);
      }
    });

    test('a list that is not full is not capped', () async {
      for (int i = 0; i < 499; i++) {
        db.docs['patients/pat1/readings/r$i'] = _reading(
          100,
          today.add(Duration(minutes: i % 1000)),
        );
      }
      await linkedCaregiver(shares: true);
      expect(session.readings, hasLength(499));
      expect(session.readingsCapped, isFalse);
    });

    test(
      'a list cut at its limit keeps the newest and builds no report from a partial day',
      () async {
        // 600 readings, one every 10 minutes, the newest 7 minutes ago
        for (int i = 0; i < 600; i++) {
          db.docs['patients/pat1/readings/r$i'] = _reading(
            100 + i % 50,
            now.subtract(Duration(minutes: 7 + i * 10)),
          );
        }
        await linkedCaregiver(shares: true);

        expect(
          session.readings,
          hasLength(FirebaseCaregiverSession.readingLimit),
        );
        expect(session.readingsCapped, isTrue);
        final DateTime oldest = session.readings.last.time;
        expect(
          oldest.isAfter(now.subtract(const Duration(minutes: 7 + 600 * 10))),
          isTrue,
        );

        expect(
          repo.reports(AccessLevel.extended, ReportPeriod.daily),
          isNotEmpty,
        );
        for (final ReportPeriod p in ReportPeriod.values) {
          for (final HealthReport r in repo.reports(AccessLevel.extended, p)) {
            expect(
              r.start!.isBefore(oldest),
              isFalse,
              reason: '${p.name} ${r.label.en} starts before $oldest',
            );
          }
        }
      },
    );
  });

  group('what is not connected', () {
    test(
      'HbA1c and the doctor instructions stay empty, even with data shared',
      () async {
        db.docs['patients/pat1/readings/a'] = _reading(
          100,
          today.add(const Duration(minutes: 5)),
        );
        db.docs['patients/pat1/reminders/r1'] = _reminder(
          'Check',
          today.add(const Duration(days: 1)),
        );
        await linkedCaregiver(shares: true);

        expect(repo.hba1c(AccessLevel.extended), isNull);
        expect(repo.instructions(AccessLevel.extended), isEmpty);
      },
    );

    test('nothing under conversations is ever read', () async {
      db.docs['conversations/c1/instructions/i1'] = <String, dynamic>{
        'title': 'Take it easy',
      };
      await linkedCaregiver(shares: true);

      expect(
        db.listened.where((String p) => p.startsWith('conversations')),
        isEmpty,
      );
      expect(repo.instructions(AccessLevel.extended), isEmpty);
    });
  });
}
