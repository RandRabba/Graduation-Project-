// Hand-written fakes for the weight tests (no extra package): an in-memory weight
// repository, a minimal in-memory Firestore for FirestoreWeightRepository, and a
// Bluetooth scanner driven by the test.
// ignore_for_file: subtype_of_sealed_class
import 'dart:async';

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/repositories.dart';
import 'package:patient_interface/scale_scanner.dart';
import 'package:patient_interface/weight.dart';

// ---- Repository ---------------------------------------------------------------------

class _Page implements Paged<WeightReading> {
  _Page(this.items, this.nextBefore);
  @override
  final List<WeightReading> items;
  @override
  final DateTime? nextBefore;
}

class FakeWeightRepository implements WeightRepository {
  FakeWeightRepository([List<WeightReading> stored = const []])
    : all = [...stored];

  final List<WeightReading> all;

  /// When set, every call fails with it.
  Object? failWith;

  /// When set, calls wait for it.
  Completer<void>? gate;

  /// When set, [add] stores the reading and THEN fails with it (the server got it,
  /// but the answer was lost), once.
  Object? failAfterStore;

  final added = <WeightReading>[];

  Future<void> _wait() async {
    if (gate != null) await gate!.future;
    if (failWith != null) throw failWith!;
  }

  @override
  Future<Paged<WeightReading>> history({
    int limit = 50,
    DateTime? before,
  }) async {
    await _wait();
    final sorted = [...all]..sort((a, b) => b.at.compareTo(a.at));
    final older = [
      for (final r in sorted)
        if (before == null || r.at.isBefore(before)) r,
    ];
    final items = older.take(limit).toList();
    return _Page(items, older.length > limit ? items.last.at : null);
  }

  @override
  Future<WeightReading?> latest() async =>
      (await history(limit: 1)).items.firstOrNull;

  @override
  Future<WeightReading?> add(WeightReading r) async {
    await _wait();
    if (!r.isValid) throw const AppException('v_weight');
    final id = '${r.source}-${r.at.toUtc().millisecondsSinceEpoch ~/ 1000}';
    if (all.any((x) => x.id == id)) return null;
    final saved = r.withId(id);
    all.add(saved);
    added.add(saved);
    final late = failAfterStore;
    if (late != null) {
      failAfterStore = null;
      throw late;
    }
    return saved;
  }
}

WeightReading weight(
  String id,
  DateTime at,
  double kg, {
  double? heightCm,
  String source = kWeightSourceManual,
}) => WeightReading(id: id, kg: kg, at: at, source: source, heightCm: heightCm);

// ---- Scanner ---------------------------------------------------------------------

class FakeScaleScanner implements ScaleScanner {
  StreamController<ScaleAdvertEvent>? _out;
  int scans = 0, stops = 0, turnOnRequests = 0;

  /// Every stream handed out, to check that old ones lost their listener.
  final streams = <StreamController<ScaleAdvertEvent>>[];

  /// The error the next scan fails with, right away.
  ScaleScanException? failNext;

  /// What [requestBluetoothOn] answers.
  bool bluetoothTurnsOn = true;

  /// False: [stop] leaves the old stream open (as a late plugin event could), so a
  /// test can check that the session no longer listens to it.
  bool closeOnStop = true;

  @override
  Stream<ScaleAdvertEvent> scan() {
    scans++;
    final out = StreamController<ScaleAdvertEvent>();
    _out = out;
    streams.add(out);
    final fail = failNext;
    failNext = null;
    if (fail != null) {
      scheduleMicrotask(() {
        out.addError(fail);
        out.close();
      });
    }
    return out.stream;
  }

  bool get scanning => _out != null && !_out!.isClosed;

  /// How many handed-out streams still have a listener (should be at most 1).
  int get listened => streams.where((c) => c.hasListener).length;

  /// One advertisement from [device] with these 181D bytes.
  void emit(List<int> data, DateTime at, {String device = 'AA:BB'}) =>
      _out?.add(ScaleAdvertEvent(device, data, at));

  /// An advertisement on an OLD stream (as if it arrived late from a stopped scan).
  void emitOn(int scan, List<int> data, DateTime at) {
    final c = streams[scan];
    if (!c.isClosed) c.add(ScaleAdvertEvent('AA:BB', data, at));
  }

  /// An error on the running scan (e.g. Bluetooth switched off during it).
  void failNow(ScaleScanException e) => _out?.addError(e);

  @override
  Future<void> stop() async {
    stops++;
    final out = _out;
    _out = null;
    // like the real scanner: close, but never wait for the done event
    if (closeOnStop && out != null && !out.isClosed) unawaited(out.close());
  }

  @override
  Future<bool> requestBluetoothOn() async {
    turnOnRequests++;
    return bluetoothTurnsOn;
  }
}

/// The verified payload: 56.35 kg.
const kVerified = [0x22, 0x06, 0x2C, 0xB2, 0x07, 0x01, 0x01, 0x01, 0x0F, 0x21];

/// A payload like [kVerified] with another weight (in 1/200 kg).
List<int> payloadFor(int raw, {int flags = 0x22}) => [
  flags,
  raw & 0xFF,
  raw >> 8,
  0xB2,
  0x07,
  0x01,
  0x01,
  0x01,
  0x0F,
  0x21,
];

// ---- Firestore ---------------------------------------------------------------------

class FakeDb implements FirebaseFirestore {
  final docs = <String, Map<String, dynamic>>{};

  @override
  CollectionReference<Map<String, dynamic>> collection(String path) =>
      _Col(this, path);

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Col implements CollectionReference<Map<String, dynamic>> {
  _Col(this.db, this.path, {this.desc = false, this.before, this.max});
  final FakeDb db;
  @override
  final String path;
  final bool desc;
  final Timestamp? before;
  final int? max;

  @override
  String get id => path.split('/').last;

  @override
  DocumentReference<Map<String, dynamic>> doc([String? id]) =>
      _Doc(db, '$path/$id');

  @override
  Query<Map<String, dynamic>> orderBy(Object field, {bool descending = false}) {
    assert(field == 'at');
    return _Col(db, path, desc: descending, before: before, max: max);
  }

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
  }) => _Col(db, path, desc: desc, before: isLessThan as Timestamp?, max: max);

  @override
  Query<Map<String, dynamic>> limit(int limit) =>
      _Col(db, path, desc: desc, before: before, max: limit);

  @override
  Future<QuerySnapshot<Map<String, dynamic>>> get([GetOptions? options]) async {
    final prefix = '$path/';
    final found = [
      for (final e in db.docs.entries)
        if (e.key.startsWith(prefix) &&
            !e.key.substring(prefix.length).contains('/'))
          _Snap(e.key.substring(prefix.length), e.value),
    ];
    Timestamp at(_Snap s) => s.data()['at'] as Timestamp;
    final kept = [
      for (final s in found)
        if (before == null || at(s).compareTo(before!) < 0) s,
    ]..sort((a, b) => desc ? at(b).compareTo(at(a)) : at(a).compareTo(at(b)));
    return _QSnap(max == null ? kept : kept.take(max!).toList());
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Doc implements DocumentReference<Map<String, dynamic>> {
  _Doc(this.db, this.path);
  final FakeDb db;
  @override
  final String path;

  @override
  String get id => path.split('/').last;

  @override
  CollectionReference<Map<String, dynamic>> collection(String name) =>
      _Col(db, '$path/$name');

  @override
  Future<DocumentSnapshot<Map<String, dynamic>>> get([
    GetOptions? options,
  ]) async => _Snap(id, db.docs[path]);

  @override
  Future<void> set(Map<String, dynamic> data, [SetOptions? options]) async =>
      db.docs[path] = {...data};

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Snap implements QueryDocumentSnapshot<Map<String, dynamic>> {
  _Snap(this.id, this._data);
  @override
  final String id;
  final Map<String, dynamic>? _data;

  @override
  bool get exists => _data != null;

  @override
  Map<String, dynamic> data() => _data!;

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _QSnap implements QuerySnapshot<Map<String, dynamic>> {
  _QSnap(this.docs);
  @override
  final List<QueryDocumentSnapshot<Map<String, dynamic>>> docs;

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}
