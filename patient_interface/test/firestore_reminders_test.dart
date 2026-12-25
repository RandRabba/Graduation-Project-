// The patient's reminders in Firestore (patients/{uid}/reminders), the ReminderList that
// mirrors them onto the device's notification schedule, and the notification ids.
// Hand-written fakes of Firestore, the repository and the scheduler (no extra package).
import 'dart:async';
import 'dart:math';

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/app_state.dart';
import 'package:patient_interface/firestore_reminders.dart';
import 'package:patient_interface/models.dart';
import 'package:patient_interface/notifications.dart';
import 'package:patient_interface/repositories.dart';

// ---- Fake Firestore: documents by path, in memory -------------------------------------

class FakeDb implements FirebaseFirestore {
  final docs = <String, Map<String, dynamic>>{};

  /// Paths whose delete is refused.
  final failDelete = <String>{};

  /// Collections that cannot be reached: asking the server fails, and the cache is empty.
  final offline = <String>{};
  var _next = 0;
  String newId() => 'auto${++_next}';

  @override
  CollectionReference<Map<String, dynamic>> collection(String path) =>
      _Collection(this, path);

  @override
  WriteBatch batch() => _Batch(this);

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

/// Deletes only. All or nothing: when one delete is refused, none happens.
class _Batch implements WriteBatch {
  _Batch(this.db);
  final FakeDb db;
  final _deletes = <String>[];

  @override
  void delete(DocumentReference document) => _deletes.add(document.path);

  @override
  Future<void> commit() async {
    if (_deletes.any(db.failDelete.contains)) {
      throw FirebaseException(plugin: 'cloud_firestore', code: 'permission-denied');
    }
    _deletes.forEach(db.docs.remove);
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

// Test-only fake; Firestore marks this @sealed so apps do not subclass it in production code.
// ignore: subtype_of_sealed_class
class _Collection implements CollectionReference<Map<String, dynamic>> {
  _Collection(
    this.db,
    this.path, [
    this._orderBy,
    this._limit,
    this._descending = false,
    this._equal = const [],
  ]);
  final FakeDb db;
  @override
  final String path;
  final String? _orderBy;
  final int? _limit;
  final bool _descending;
  final List<(String, Object?)> _equal;

  @override
  String get id => path.split('/').last;

  @override
  DocumentReference<Map<String, dynamic>> doc([String? id]) =>
      _Doc(db, '$path/${id ?? db.newId()}');

  @override
  Query<Map<String, dynamic>> orderBy(Object field, {bool descending = false}) {
    return _Collection(db, path, field as String, _limit, descending, _equal);
  }

  /// Only `isEqualTo` is supported; a document must match every one.
  @override
  Query<Map<String, dynamic>> where(
    Object field, {
    Object? isEqualTo,
    Object? isNotEqualTo,
    Object? isLessThan,
    Object? isLessThanOrEqualTo,
    Object? isGreaterThan,
    Object? isGreaterThanOrEqualTo,
    Object? arrayContains,
    Iterable<Object?>? arrayContainsAny,
    Iterable<Object?>? whereIn,
    Iterable<Object?>? whereNotIn,
    bool? isNull,
  }) {
    if (isEqualTo == null) throw UnimplementedError('only isEqualTo');
    return _Collection(db, path, _orderBy, _limit, _descending, [
      ..._equal,
      (field as String, isEqualTo),
    ]);
  }

  @override
  Query<Map<String, dynamic>> limit(int limit) =>
      _Collection(db, path, _orderBy, limit, _descending, _equal);

  @override
  Future<QuerySnapshot<Map<String, dynamic>>> get([GetOptions? options]) async {
    if (db.offline.contains(path)) {
      if (options?.source != Source.server) return _Query([]);
      throw FirebaseException(plugin: 'cloud_firestore', code: 'unavailable');
    }
    final prefix = '$path/';
    final found = [
      for (final e in db.docs.entries)
        if (e.key.startsWith(prefix) && !e.key.substring(prefix.length).contains('/'))
          _QueryDoc(e.key.substring(prefix.length), {...e.value}),
    ];
    for (final (field, value) in _equal) {
      found.removeWhere((d) => d.data()[field] != value);
    }
    final field = _orderBy;
    if (field != null) {
      // Firestore leaves out documents without the ordered field
      found.removeWhere((d) => d.data()[field] is! Timestamp);
      found.sort(
        (a, b) =>
            (a.data()[field] as Timestamp).compareTo(b.data()[field] as Timestamp) *
            (_descending ? -1 : 1),
      );
    }
    return _Query(found.take(_limit ?? found.length).toList());
  }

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
  String get id => path.split('/').last;

  @override
  CollectionReference<Map<String, dynamic>> collection(String name) =>
      _Collection(db, '$path/$name');

  @override
  Future<DocumentSnapshot<Map<String, dynamic>>> get([GetOptions? options]) async =>
      _Snapshot(db.docs[path]);

  @override
  Future<void> set(Map<String, dynamic> data, [SetOptions? options]) async =>
      db.docs[path] = {...data};

  @override
  Future<void> update(Map<Object, Object?> data) async {
    final old = db.docs[path];
    if (old == null) {
      throw FirebaseException(plugin: 'cloud_firestore', code: 'not-found');
    }
    db.docs[path] = {...old, for (final e in data.entries) '${e.key}': e.value};
  }

  @override
  Future<void> delete() async {
    if (db.failDelete.contains(path)) {
      throw FirebaseException(plugin: 'cloud_firestore', code: 'permission-denied');
    }
    db.docs.remove(path);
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
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Query implements QuerySnapshot<Map<String, dynamic>> {
  _Query(this.docs);
  @override
  final List<QueryDocumentSnapshot<Map<String, dynamic>>> docs;
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

// ---- Fake scheduler and a repository whose answers the test releases ----------------

/// Records every list it is asked to schedule. With [gate] set, each sync waits for it.
class FakeScheduler implements ReminderScheduler {
  final synced = <List<Reminder>>[];
  Completer<void>? gate;
  var running = 0, maxRunning = 0;

  List<String> get lastIds => [for (final r in synced.last) r.id!];

  @override
  Future<bool> requestPermission() async => true;

  @override
  Future<void> sync(List<Reminder> reminders) async {
    running++;
    maxRunning = max(maxRunning, running);
    synced.add([...reminders]);
    try {
      await gate?.future;
    } finally {
      running--;
    }
  }

  @override
  Future<void> cancelAll() async => synced.add(const []);
}

/// A repository whose calls finish only when the test completes them.
class SlowRepo implements ReminderRepository {
  final lists = <Completer<List<Reminder>>>[];
  final saves = <Completer<Reminder>>[];

  @override
  Future<List<Reminder>> list() => (lists..add(Completer())).last.future;

  @override
  Future<Reminder> save(Reminder r) => (saves..add(Completer())).last.future;

  @override
  Future<Reminder> setEnabled(String id, bool enabled) => throw UnimplementedError();

  @override
  Future<void> delete(String id) async {}
}

// ---- Helpers ---------------------------------------------------------------------------

final _future = DateTime.now().add(const Duration(days: 2));

Reminder reminder(
  String title, {
  String? id,
  DateTime? at,
  ReminderRepeat repeat = ReminderRepeat.none,
  bool enabled = true,
  bool completed = false,
}) => Reminder(
  id: id,
  title: title,
  description: 'about $title',
  category: 'meal',
  dueAt: at ?? _future,
  repeat: repeat,
  enabled: enabled,
  completed: completed,
);

Matcher failsWith(String key) =>
    throwsA(isA<AppException>().having((e) => e.key, 'key', key));

/// Lets pending futures run.
Future<void> settle() => Future<void>.delayed(Duration.zero);

void main() {
  late FakeDb db;
  String? uid;
  late FirestoreReminderRepository repo;

  setUp(() {
    db = FakeDb();
    uid = 'p1';
    repo = FirestoreReminderRepository(firestore: db, uid: () => uid);
  });

  group('FirestoreReminderRepository', () {
    test('a new reminder is a document of the patient, with every field', () async {
      final at = DateTime(2027, 1, 5, 8, 30);
      final saved = await repo.save(
        reminder('Lunch', at: at, repeat: ReminderRepeat.daily),
      );
      expect(saved.id, 'auto1');
      final d = db.docs['patients/p1/reminders/auto1']!;
      expect(d['title'], 'Lunch');
      expect(d['description'], 'about Lunch');
      expect(d['category'], 'meal');
      expect(d['dueAt'], Timestamp.fromDate(at));
      expect(d['repeat'], 'daily');
      expect(d['enabled'], true);
      expect(d['completed'], false);
      expect(d['source'], 'patient');
      expect(d.containsKey('assignedBy'), isTrue);
      expect(d['assignedBy'], isNull);
      expect(d['createdAt'], FieldValue.serverTimestamp());
      expect(d['updatedAt'], FieldValue.serverTimestamp());
      expect(d.keys, hasLength(11));

      final listed = (await repo.list()).single;
      expect(listed.id, 'auto1');
      expect(listed.title, 'Lunch');
      expect(listed.dueAt, at);
      expect(listed.repeat, ReminderRepeat.daily);
      expect(listed.fromDoctor, isFalse);
    });

    test('lists the soonest first', () async {
      await repo.save(reminder('later', at: DateTime(2027, 3, 1)));
      await repo.save(reminder('sooner', at: DateTime(2027, 2, 1)));
      expect([for (final r in await repo.list()) r.title], ['sooner', 'later']);
    });

    test('editing keeps when it was made and by whom', () async {
      final saved = await repo.save(reminder('Lunch'));
      final path = 'patients/p1/reminders/${saved.id}';
      db.docs[path]!['createdAt'] = Timestamp.fromDate(DateTime(2026, 12, 1));
      final at = DateTime(2027, 2, 2, 13);
      final edited = await repo.save(
        Reminder(id: saved.id, title: 'Late lunch', dueAt: at, category: 'meal'),
      );
      expect(edited.id, saved.id);
      final d = db.docs[path]!;
      expect(d['title'], 'Late lunch');
      expect(d['description'], '');
      expect(d['dueAt'], Timestamp.fromDate(at));
      expect(d['createdAt'], Timestamp.fromDate(DateTime(2026, 12, 1)));
      expect(d['source'], 'patient');
      expect(d['updatedAt'], FieldValue.serverTimestamp());
      expect((await repo.list()).single.title, 'Late lunch');
    });

    test('switching off and on', () async {
      final saved = await repo.save(reminder('Walk'));
      final off = await repo.setEnabled(saved.id!, false);
      expect(off.enabled, isFalse);
      expect(off.title, 'Walk');
      expect((await repo.list()).single.enabled, isFalse);
      expect((await repo.setEnabled(saved.id!, true)).enabled, isTrue);
    });

    test('marking done and not done again', () async {
      final saved = await repo.save(reminder('Strips'));
      await repo.save(saved.copyWith(completed: true));
      expect((await repo.list()).single.completed, isTrue);
      await repo.save(saved.copyWith(completed: false));
      expect((await repo.list()).single.completed, isFalse);
    });

    test('deleting', () async {
      final a = await repo.save(reminder('a'));
      await repo.save(reminder('b'));
      await repo.delete(a.id!);
      expect([for (final r in await repo.list()) r.title], ['b']);
      expect(db.docs.containsKey('patients/p1/reminders/${a.id}'), isFalse);
    });

    test('editing a reminder deleted meanwhile fails instead of creating it', () async {
      final a = await repo.save(reminder('a'));
      await repo.delete(a.id!);
      await expectLater(repo.save(a), throwsA(isA<AppException>()));
      await expectLater(repo.setEnabled(a.id!, false), throwsA(isA<AppException>()));
      expect(db.docs, isEmpty);
    });

    test('a second patient sees only their own reminders', () async {
      await repo.save(reminder('mine'));
      uid = 'p2';
      expect(await repo.list(), isEmpty);
      await repo.save(reminder('theirs'));
      expect([for (final r in await repo.list()) r.title], ['theirs']);
      uid = 'p1';
      expect([for (final r in await repo.list()) r.title], ['mine']);
    });

    test('signed out: nothing is read or written', () async {
      uid = null;
      await expectLater(repo.list(), failsWith('session_expired'));
      await expectLater(repo.save(reminder('x')), failsWith('session_expired'));
      expect(db.docs, isEmpty);
    });

    test('skips documents without a title or a time', () async {
      await repo.save(reminder('ok'));
      final good = db.docs.values.single;
      db.docs['patients/p1/reminders/x1'] = {...good, 'title': ''};
      db.docs['patients/p1/reminders/x2'] = {...good, 'title': 3};
      db.docs['patients/p1/reminders/x3'] = {...good, 'dueAt': '2027-01-01'};
      expect([for (final r in await repo.list()) r.title], ['ok']);
    });
  });

  group('reminderFromData', () {
    final at = Timestamp.fromDate(DateTime(2027, 1, 1, 9));

    test('fills in what is missing or unknown', () {
      final r = reminderFromData('r1', {'title': 'Walk', 'dueAt': at})!;
      expect(r.description, '');
      expect(r.category, 'general');
      expect(r.repeat, ReminderRepeat.none);
      expect(r.enabled, isTrue);
      expect(r.completed, isFalse);
      expect(r.assignedBy, isNull);
      expect(
        reminderFromData('r1', {'title': 'Walk', 'dueAt': at, 'repeat': 'hourly'})!.repeat,
        ReminderRepeat.none,
      );
    });

    test('reads a doctor name when one is stored', () {
      final r = reminderFromData('r1', {'title': 'Test', 'dueAt': at, 'assignedBy': 'Dr. A'})!;
      expect(r.fromDoctor, isTrue);
    });

    test('null data is no reminder', () {
      expect(reminderFromData('r1', null), isNull);
    });
  });

  group('ReminderList', () {
    late FakeScheduler scheduler;
    late ReminderList list;

    setUp(() {
      scheduler = FakeScheduler();
      list = ReminderList(repo, scheduler);
    });

    test('after load the device schedule gets the stored reminders', () async {
      final a = await repo.save(reminder('a'));
      final b = await repo.save(reminder('b', at: _future.add(const Duration(hours: 1))));
      await list.load();
      expect([for (final r in list.items) r.id], [a.id, b.id]);
      expect(scheduler.lastIds, [a.id, b.id]);
    });

    test('save, edit, switch off, mark done and delete reach the store and the schedule',
        () async {
      await list.load();
      final a = await list.save(reminder('a'));
      expect(scheduler.lastIds, [a.id]);

      await list.save(Reminder(id: a.id, title: 'a2', dueAt: _future));
      expect(list.items.single.title, 'a2');

      await list.toggle(list.items.single, false);
      expect(list.items.single.enabled, isFalse);
      expect(scheduler.synced.last.single.enabled, isFalse);

      await list.setCompleted(list.items.single, true);
      expect(list.items.single.completed, isTrue);

      await list.remove(list.items.single);
      expect(list.items, isEmpty);
      expect(scheduler.synced.last, isEmpty);
      expect(await repo.list(), isEmpty);
    });

    test('switching accounts never keeps the previous reminders', () async {
      await repo.save(reminder('p1 only'));
      await list.load();
      expect(list.items, hasLength(1));

      await list.clear(); // sign-out
      expect(list.items, isEmpty);
      expect(list.loaded, isFalse);
      expect(scheduler.synced.last, isEmpty);

      uid = 'p2';
      await list.load();
      expect(list.items, isEmpty);
      expect(scheduler.synced.last, isEmpty);
      final mine = await list.save(reminder('p2 only'));
      expect(scheduler.lastIds, [mine.id]);
    });

    test('a load that ends after sign-out is dropped', () async {
      final slow = SlowRepo();
      final l = ReminderList(slow, scheduler);
      final loading = l.load();
      await l.clear();
      slow.lists.single.complete([reminder('old', id: 'old')]);
      await loading;
      expect(l.items, isEmpty);
      expect(scheduler.synced.expand((x) => x), isEmpty);
    });

    test('a save that ends after sign-out is not shown or scheduled', () async {
      final slow = SlowRepo();
      final l = ReminderList(slow, scheduler);
      final saving = l.save(reminder('old'));
      await l.clear();
      slow.saves.single.complete(reminder('old', id: 'old'));
      await saving;
      expect(l.items, isEmpty);
      expect(scheduler.synced.expand((x) => x), isEmpty);
    });

    test('an older load does not undo a newer one or a change made meanwhile', () async {
      final slow = SlowRepo();
      final l = ReminderList(slow, scheduler);
      final first = l.load();
      final second = l.load();
      slow.lists[1].complete([reminder('new', id: 'new')]);
      await second;
      slow.lists[0].complete([reminder('old', id: 'old')]);
      await first;
      expect([for (final r in l.items) r.id], ['new']);
      expect(scheduler.lastIds, ['new']);
    });

    test('one sync at a time, and the newest list wins', () async {
      await list.load();
      final a = await list.save(reminder('a'));
      final b = await list.save(reminder('b'));
      scheduler.synced.clear();

      // the device is slow: hold every sync until released
      final gate = scheduler.gate = Completer<void>();
      final deleting = list.remove(a); // starts a sync with [b]
      await settle();
      final saving = list.save(reminder('c')); // waits
      await settle();
      final deletingB = list.remove(b); // replaces the waiting list
      await settle();
      expect(scheduler.running, 1);
      gate.complete();
      await Future.wait([deleting, saving, deletingB]);

      expect(scheduler.maxRunning, 1);
      // the first (already running) and then only the newest list
      expect(scheduler.synced, hasLength(2));
      expect([for (final r in scheduler.synced.last) r.title], ['c']);
    });

    test('a sync that fails does not fail the save, and later syncs still run', () async {
      final failing = _FailingScheduler();
      final l = ReminderList(repo, failing);
      final saved = await l.save(reminder('a'));
      expect(saved.id, isNotNull);
      await l.remove(saved);
      expect(failing.calls, 2);
    });
  });

  group('remindersToSchedule', () {
    final now = DateTime(2026, 12, 10, 12);

    test('only reminders that are on, not done and still ahead', () {
      final items = [
        reminder('future', id: '1', at: DateTime(2026, 12, 10, 18)),
        reminder('off', id: '2', at: DateTime(2026, 12, 10, 18), enabled: false),
        reminder('done', id: '3', at: DateTime(2026, 12, 10, 18), completed: true),
        reminder('past one-off', id: '4', at: DateTime(2026, 12, 10, 11, 59)),
        reminder('unsaved', at: DateTime(2026, 12, 10, 18)),
        reminder(
          'daily since last week',
          id: '5',
          at: DateTime(2026, 12, 1, 8),
          repeat: ReminderRepeat.daily,
        ),
        reminder(
          'weekly, off',
          id: '6',
          at: DateTime(2026, 12, 1, 8),
          repeat: ReminderRepeat.weekly,
          enabled: false,
        ),
      ];
      final out = remindersToSchedule(items, now);
      expect([for (final (r, _) in out) r.title], ['future', 'daily since last week']);
      expect(out[0].$2, DateTime(2026, 12, 10, 18));
      expect(out[1].$2, DateTime(2026, 12, 11, 8));
    });

    test('a one-off exactly now still rings', () {
      expect(remindersToSchedule([reminder('now', id: '1', at: now)], now), hasLength(1));
    });
  });

  group('notificationId', () {
    test('is the 31-bit FNV-1a hash of the whole id', () {
      expect(notificationId(''), 0x811c9dc5 & 0x7FFFFFFF);
      expect(notificationId('a'), 0xe40c292c & 0x7FFFFFFF);
      expect(notificationId('foobar'), 0xbf9cf968 & 0x7FFFFFFF);
    });

    test('ids that once shared the same hex digits differ now', () {
      // the old scheme read only hex digits: rem1 and rem10 were both 0xe100000
      expect(notificationId('rem1'), isNot(notificationId('rem10')));
      expect(notificationId('abc'), isNot(notificationId('a-b-c')));
    });

    test('no collisions across many random Firestore ids', () {
      const chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';
      final rnd = Random(20261209);
      final seen = <int, String>{};
      for (var i = 0; i < 5000; i++) {
        final id = String.fromCharCodes([
          for (var j = 0; j < 20; j++) chars.codeUnitAt(rnd.nextInt(chars.length)),
        ]);
        final n = notificationId(id);
        expect(n, inInclusiveRange(0, 0x7FFFFFFF));
        expect(notificationId(id), n, reason: 'stable');
        final other = seen[n];
        expect(other == null || other == id, isTrue, reason: '$id and $other');
        seen[n] = id;
      }
    });
  });
}

class _FailingScheduler implements ReminderScheduler {
  var calls = 0;
  @override
  Future<bool> requestPermission() async => true;
  @override
  Future<void> sync(List<Reminder> reminders) async {
    calls++;
    throw StateError('exact alarms refused');
  }

  @override
  Future<void> cancelAll() async {}
}
