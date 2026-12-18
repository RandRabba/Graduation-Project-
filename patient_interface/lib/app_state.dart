import 'dart:async';
import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:flutter/material.dart';
import 'app_error.dart';
import 'auth.dart';
import 'firestore_repositories.dart'
    show alertToData, notificationIdFor, sosAlert, sosNotificationData;
import 'meal_analysis.dart';
import 'models.dart';
import 'notifications.dart';
import 'repositories.dart';
import 'simulator_inbox.dart' show kSimulatorSource;
import 'weight.dart';

/// App-wide preferences. Kept in memory only — add shared_preferences to remember them between launches.
class AppSettings extends ChangeNotifier {
  ThemeMode _themeMode = ThemeMode.system;
  Locale _locale = const Locale('en');

  ThemeMode get themeMode => _themeMode;
  set themeMode(ThemeMode m) {
    if (m == _themeMode) return;
    _themeMode = m;
    notifyListeners();
  }

  Locale get locale => _locale;
  set locale(Locale l) {
    if (l == _locale) return;
    _locale = l;
    notifyListeners();
  }
}

/// The paired sensor, shared by the Sensor, Summary and Profile tabs.
class SensorSession extends ChangeNotifier {
  static const warmup = Duration(minutes: 30);

  DateTime? _startedAt;
  String? _code;
  Timer? _ticker;

  /// Today's readings from the backend (see [loadToday]). Offset(hourOfDay 0-24, glucose in mg/dL).
  final List<Offset> _readings = [];

  /// Whether the newest of today's readings came from the sensor simulator.
  bool get latestSimulated => _latestSimulated;
  bool _latestSimulated = false;

  /// Replaces [readings] with today's readings stored for the signed-in patient.
  Future<void> loadToday(GlucoseRepository repo) async {
    final n = DateTime.now();
    final start = DateTime(n.year, n.month, n.day);
    final today = <GlucoseReading>[];
    DateTime? before;
    do {
      final page = await repo.history(limit: 200, before: before);
      final items = page.items;
      today.addAll(items.where((r) => !r.at.isBefore(start)));
      before = page.nextBefore;
      if (items.isEmpty || items.last.at.isBefore(start)) break;
    } while (before != null);
    // [today] is newest first
    _latestSimulated =
        today.isNotEmpty && today.first.source == kSimulatorSource;
    _readings
      ..clear()
      ..addAll([
        for (final r in today.reversed)
          Offset(r.at.hour + r.at.minute / 60, r.value),
      ]);
    notifyListeners();
  }

  /// Shows a reading the patient just saved without waiting for the next reload.
  void addLocal(DateTime at, double mgdl) {
    final n = DateTime.now();
    if (at.year != n.year || at.month != n.month || at.day != n.day) return;
    _latestSimulated = false; // the patient has just entered one
    _readings
      ..add(Offset(at.hour + at.minute / 60, mgdl))
      ..sort((a, b) => a.dx.compareTo(b.dx));
    notifyListeners();
  }

  List<Offset> get readings => List.unmodifiable(_readings);
  Offset? get latest => _readings.isEmpty ? null : _readings.last;

  DateTime? get startedAt => _startedAt;
  String? get code => _code;
  bool get paired => _startedAt != null;

  Duration get remaining {
    final s = _startedAt;
    if (s == null) return warmup;
    final left = warmup - DateTime.now().difference(s);
    return left.isNegative ? Duration.zero : left;
  }

  bool get warming => paired && remaining > Duration.zero;
  double get warmupProgress => 1 - remaining.inSeconds / warmup.inSeconds;

  void pair(String code) {
    // TODO: hand `code` to your real Dexcom pairing logic (BLE / API).
    _code = code;
    _startedAt = DateTime.now();
    _ticker?.cancel();
    _ticker = Timer.periodic(const Duration(seconds: 1), (t) {
      if (!warming) t.cancel();
      notifyListeners();
    });
    notifyListeners();
  }

  void remove() {
    _ticker?.cancel();
    _startedAt = null;
    _code = null;
    _readings.clear();
    _latestSimulated = false;
    notifyListeners();
  }

  @override
  void dispose() {
    _ticker?.cancel();
    super.dispose();
  }
}

/// The signed-in patient's glucose readings, for the Summary: the last [days] days, and
/// older days when the patient picks an older period ([ensureFrom]).
///
/// Loaded once per sign-in, every page needed (not on each rebuild), then kept in step with
/// [addAll] when the patient saves a reading. Separate from [SensorSession], whose timer
/// notifies every second, so that timer never reloads anything.
class GlucoseTrendData extends ChangeNotifier {
  static const days = 90;
  static const _page = 200;

  final Map<String, GlucoseReading> _byId = {};
  GlucoseRepository? _repo;
  bool _loading = false, _loaded = false;
  Object? _error;

  /// Every stored reading taken on or after this local midnight is in [readings].
  DateTime? _coveredFrom;

  /// The older-period loads, one after the other.
  Future<void>? _older;

  // Bumped by every load and clear, so a slow load of an earlier account is dropped.
  int _generation = 0;

  /// In no set order; one entry per reading id.
  List<GlucoseReading> get readings => List.unmodifiable(_byId.values);
  bool get loading => _loading;

  /// True once a load finished; a reading added locally does not make it true.
  bool get loaded => _loaded;

  /// Why the last load failed; null while loading or after a successful load.
  Object? get error => _error;

  /// Whether every stored reading from the local day of [from] on has been loaded,
  /// so numbers for a period starting there are complete.
  bool covers(DateTime from) {
    final c = _coveredFrom;
    return _loaded &&
        c != null &&
        !DateTime(from.year, from.month, from.day).isBefore(c);
  }

  /// The readings taken from [start] on, from [before] (or the newest) back, every page.
  Future<List<GlucoseReading>?> _fetch(
    GlucoseRepository repo,
    int generation, {
    required DateTime start,
    DateTime? before,
  }) async {
    final found = <GlucoseReading>[];
    do {
      final page = await repo.history(limit: _page, before: before);
      if (generation != _generation) return null;
      final items = page.items;
      found.addAll(items.where((r) => !r.at.isBefore(start)));
      before = page.nextBefore;
      if (items.isEmpty || items.last.at.isBefore(start)) break;
    } while (before != null);
    return found;
  }

  /// Loads the readings of the last [days] local days from [repo].
  Future<void> load(GlucoseRepository repo, {DateTime? now}) async {
    final generation = ++_generation;
    _repo = repo;
    _byId.clear(); // readings added from here on are kept, and merged by id
    _loading = true;
    _loaded = false;
    _error = null;
    _coveredFrom = null;
    _older = null;
    notifyListeners();
    try {
      final n = now ?? DateTime.now();
      final start = DateTime(n.year, n.month, n.day - (days - 1));
      final found = await _fetch(repo, generation, start: start);
      if (found == null) return;
      for (final r in found) {
        _byId[r.id] = r;
      }
      _coveredFrom = start;
      _loaded = true;
    } catch (e) {
      if (generation == _generation) _error = e;
    } finally {
      if (generation == _generation) {
        _loading = false;
        notifyListeners();
      }
    }
  }

  /// Loads again after a failure, from the repository of the last load.
  Future<void> retry() async {
    final repo = _repo;
    if (repo != null) await load(repo);
  }

  /// Loads the readings older than what is loaded, back to the local day of [from], with
  /// `history(before:)`. [covers] turns true only once the whole period is loaded. Throws
  /// when a page cannot be read. Does nothing before the first load has finished, or when
  /// the readings are dropped meanwhile (sign-out, another account).
  Future<void> ensureFrom(DateTime from) {
    final target = DateTime(from.year, from.month, from.day);
    final generation = _generation;
    // one at a time, each continuing from where the previous one ended
    final run = (_older ?? Future<void>.value())
        .catchError((Object _) {})
        .then((_) => _loadOlder(target, generation));
    _older = run;
    return run;
  }

  Future<void> _loadOlder(DateTime target, int generation) async {
    final repo = _repo, coveredFrom = _coveredFrom;
    if (generation != _generation || !_loaded || repo == null) return;
    if (coveredFrom == null || !target.isBefore(coveredFrom)) return;
    final found = await _fetch(
      repo,
      generation,
      start: target,
      before: coveredFrom,
    );
    if (found == null) return;
    for (final r in found) {
      _byId.putIfAbsent(r.id, () => r);
    }
    _coveredFrom = target;
    notifyListeners();
  }

  /// Adds readings the patient just saved, without reloading.
  void addAll(Iterable<GlucoseReading> readings) {
    var changed = false;
    for (final r in readings) {
      _byId[r.id] = r;
      changed = true;
    }
    if (changed) notifyListeners();
  }

  /// Forgets a reading the patient deleted, without reloading.
  void remove(String id) {
    if (_byId.remove(id) != null) notifyListeners();
  }

  /// Forgets everything (sign-out). A load still running is ignored when it ends.
  void clear() {
    _generation++;
    _byId.clear();
    _repo = null;
    _loading = false;
    _loaded = false;
    _error = null;
    _coveredFrom = null;
    _older = null;
    notifyListeners();
  }
}

/// The signed-in patient's weight records, newest first, for the Summary card and the
/// weight trend: every reading of the last [days] days, and always the newest page
/// (so the latest weight and the change are known even after a long pause).
///
/// Loaded once per sign-in and kept in step with [add] when the patient saves one.
class WeightData extends ChangeNotifier {
  static const days = 90;
  static const _page = 100;

  final Map<String, WeightReading> _byId = {};
  WeightRepository? _repo;
  bool _loading = false, _loaded = false;
  Object? _error;
  int _generation = 0;

  /// Newest first.
  List<WeightReading> get readings =>
      _byId.values.toList()..sort((a, b) => b.at.compareTo(a.at));

  WeightReading? get latest {
    final r = readings;
    return r.isEmpty ? null : r.first;
  }

  /// The reading before [latest], for the change.
  WeightReading? get previous {
    final r = readings;
    return r.length < 2 ? null : r[1];
  }

  /// The height of the newest reading that has one: the default for the next reading.
  double? get lastHeightCm {
    for (final r in readings) {
      if (r.heightCm != null) return r.heightCm;
    }
    return null;
  }

  bool get loading => _loading;
  bool get loaded => _loaded;
  Object? get error => _error;

  Future<void> load(WeightRepository repo, {DateTime? now}) async {
    final generation = ++_generation;
    _repo = repo;
    _byId.clear();
    _loading = true;
    _loaded = false;
    _error = null;
    notifyListeners();
    try {
      final n = now ?? DateTime.now();
      final start = DateTime(n.year, n.month, n.day - (days - 1));
      DateTime? before;
      var first = true;
      do {
        final page = await repo.history(limit: _page, before: before);
        if (generation != _generation) return;
        for (final r in page.items) {
          if (first || !r.at.isBefore(start)) _byId[r.id] = r;
        }
        first = false;
        before = page.nextBefore;
        if (page.items.isEmpty || page.items.last.at.isBefore(start)) break;
      } while (before != null);
      _loaded = true;
    } catch (e) {
      if (generation == _generation) _error = e;
    } finally {
      if (generation == _generation) {
        _loading = false;
        notifyListeners();
      }
    }
  }

  Future<void> retry() async {
    final repo = _repo;
    if (repo != null) await load(repo);
  }

  /// A reading the patient just saved, without reloading.
  void add(WeightReading r) {
    _byId[r.id] = r;
    notifyListeners();
  }

  /// Forgets everything (sign-out). A load still running is ignored when it ends.
  void clear() {
    _generation++;
    _byId.clear();
    _repo = null;
    _loading = false;
    _loaded = false;
    _error = null;
    notifyListeners();
  }
}

/// Meals the user has analyzed, newest first. In memory only, like [AppSettings].
class MealLog extends ChangeNotifier {
  final List<MealEntry> _entries = [];

  List<MealEntry> get entries => List.unmodifiable(_entries.reversed);

  List<MealEntry> get today {
    final n = DateTime.now();
    return entries
        .where(
          (e) =>
              e.at.year == n.year && e.at.month == n.month && e.at.day == n.day,
        )
        .toList();
  }

  void add(MealEntry e) {
    _entries.add(e);
    notifyListeners();
  }

  void remove(MealEntry e) {
    _entries.remove(e);
    notifyListeners();
  }

  void clear() {
    _entries.clear();
    notifyListeners();
  }
}

/// Unread alert count for badges. Refreshed after anything that can create or read alerts.
class AlertInbox extends ChangeNotifier {
  AlertInbox(this._alerts);
  final AlertRepository _alerts;
  int _unread = 0;

  int get unread => _unread;
  set unread(int n) {
    if (n == _unread) return;
    _unread = n;
    notifyListeners();
  }

  Future<void> refresh() async {
    try {
      unread = await _alerts.unreadCount();
    } catch (_) {
      // the badge is a hint; the Alerts screen shows the real error
    }
  }
}

/// The patient's reminders, mirrored onto the device's notification schedule.
///
/// The device schedule is changed by one sync at a time, and always ends up matching the
/// latest list: a sync asked for while another runs waits, and only the newest waiting list
/// is applied, so an older sync can never bring back a reminder deleted since.
/// Results that arrive after [clear] (sign-out) are dropped, so one account's reminders are
/// never shown or scheduled for the next.
class ReminderList extends ChangeNotifier {
  ReminderList(this._repo, this.scheduler);
  final ReminderRepository _repo;
  final ReminderScheduler scheduler;

  List<Reminder> _items = [];
  bool _loaded = false;

  /// Changes on every [clear]: work started before it belongs to the previous account.
  int _account = 0;

  /// Changes on every [load] and local change: an older load must not overwrite them.
  int _version = 0;

  /// The list the device should end up with, while a sync is running; null when none waits.
  List<Reminder>? _pendingSync;
  Future<void>? _syncing;

  List<Reminder> get items => List.unmodifiable(_items);
  bool get loaded => _loaded;

  /// Reads the reminders again and makes the device schedule match them.
  Future<void> load() async {
    final account = _account;
    final version = ++_version;
    final items = await _repo.list();
    if (account != _account || version != _version) return;
    _items = items;
    _loaded = true;
    notifyListeners();
    await _sync();
  }

  /// Creates or updates [r] and returns the saved copy.
  Future<Reminder> save(Reminder r) async {
    final account = _account;
    final saved = await _repo.save(r);
    if (account == _account) await _replace(saved);
    return saved;
  }

  Future<void> toggle(Reminder r, bool enabled) async {
    final account = _account;
    final saved = await _repo.setEnabled(r.id!, enabled);
    if (account == _account) await _replace(saved);
  }

  /// Marks [r] done (or not done again). Done reminders stop ringing.
  Future<void> setCompleted(Reminder r, bool completed) async {
    final account = _account;
    final saved = await _repo.save(r.copyWith(completed: completed));
    if (account == _account) await _replace(saved);
  }

  Future<void> remove(Reminder r) async {
    final account = _account;
    await _repo.delete(r.id!);
    if (account != _account) return;
    _version++;
    _items = [..._items.where((x) => x.id != r.id)];
    notifyListeners();
    await _sync();
  }

  /// Forget everything on sign-out, including scheduled notifications.
  Future<void> clear() async {
    _account++;
    _version++;
    _items = [];
    _loaded = false;
    notifyListeners();
    await _sync(); // an empty list: cancels every reminder notification
  }

  Future<void> _replace(Reminder saved) async {
    _version++;
    _items = [..._items.where((x) => x.id != saved.id), saved]
      ..sort((a, b) => a.dueAt.compareTo(b.dueAt));
    notifyListeners();
    await _sync();
  }

  /// Asks for the device schedule to match the current list. Completes once a sync that
  /// includes this list has finished.
  Future<void> _sync() {
    _pendingSync = List.unmodifiable(_items);
    return _syncing ??= _runSyncs();
  }

  Future<void> _runSyncs() async {
    try {
      while (_pendingSync != null) {
        final list = _pendingSync!;
        _pendingSync = null;
        try {
          await scheduler.sync(list);
        } catch (e) {
          // saving must not fail because the OS refused a notification
          debugPrint('Could not schedule reminders: $e');
        }
      }
    } finally {
      _syncing = null;
    }
  }
}

/// The caregiver the patient added by email, kept in step with Firestore.
///
/// The invitation is the document `links/{caregiverEmail}`. The caregiver
/// registers in the Caregiver app with that email and the document becomes
/// `active`. Deleting it ends the caregiver's access at once.
class CaregiverAssignment extends ChangeNotifier {
  CaregiverAssignment({FirebaseFirestore? firestore})
    : _dbOverride = firestore;

  // Resolved on first use so tests can build it without Firebase.
  final FirebaseFirestore? _dbOverride;
  FirebaseFirestore get _db => _dbOverride ?? FirebaseFirestore.instance;

  StreamSubscription<QuerySnapshot<Map<String, dynamic>>>? _sub;
  String? _uid;
  String? _email;
  String? _status;
  bool _shareGlucose = true;

  /// The caregiver's email, or null when none was added.
  String? get email => _email;

  /// `pending` (they have not registered yet) or `active`; null without a caregiver.
  String? get status => _status;
  bool get active => _status == 'active';

  /// Whether the caregiver may read the glucose history.
  bool get shareGlucose => _shareGlucose;

  /// Starts following this patient's link. Call when the patient signs in.
  void bind(String uid) {
    if (_uid == uid) return;
    unbind();
    _uid = uid;
    _sub = _db
        .collection('links')
        .where('patientUid', isEqualTo: uid)
        .limit(1)
        .snapshots()
        .listen(
          _onSnapshot,
          onError: (Object e) => debugPrint('Caregiver link: $e'),
        );
  }

  /// Stops following and forgets the link locally. It does not delete it.
  void unbind() {
    _sub?.cancel();
    _sub = null;
    _uid = null;
    if (_email != null || _status != null) {
      _email = null;
      _status = null;
      notifyListeners();
    }
  }

  void _onSnapshot(QuerySnapshot<Map<String, dynamic>> s) {
    if (s.docs.isEmpty) {
      _email = null;
      _status = null;
    } else {
      final d = s.docs.first;
      final data = d.data();
      _email = d.id;
      _status = data['status'] == 'active' ? 'active' : 'pending';
      _shareGlucose = data['shareGlucose'] != false;
    }
    notifyListeners();
  }

  /// Adds [email] as the caregiver, replacing the current one. One caregiver
  /// email follows one patient: if another patient already added it, this
  /// throws `err_link_taken`.
  Future<void> assign(String email) async {
    final uid = _uid;
    if (uid == null) throw const AppException('error_generic');
    final mail = email.trim().toLowerCase();
    if (mail == _email) return;
    final links = _db.collection('links');
    final batch = _db.batch();
    final old = _email;
    if (old != null) batch.delete(links.doc(old));
    batch.set(links.doc(mail), <String, Object?>{
      'patientUid': uid,
      'caregiverEmail': mail,
      'status': 'pending',
      'shareGlucose': true,
      'createdAt': FieldValue.serverTimestamp(),
    });
    try {
      await batch.commit();
    } on FirebaseException catch (e) {
      throw e.code == 'permission-denied'
          ? const AppException('err_link_taken')
          : AppException.of(e);
    }
  }

  /// Removes the caregiver. They lose access immediately.
  Future<void> remove() async {
    final mail = _email;
    if (mail == null) return;
    try {
      await _db.collection('links').doc(mail).delete();
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
  }

  /// Records the SOS in the patient's own alert list and, when a caregiver has
  /// been added, sends them a notification. Returns whether a caregiver who
  /// has registered will see it (false: none added, or not registered yet).
  /// Both documents are written together and are named after the same SOS, so
  /// the alert list can show whether the caregiver has opened it.
  Future<bool> sendSos({required String patientName, String? message}) async {
    final uid = _uid;
    if (uid == null) return false;
    final mail = _email;
    final notified = mail != null && active;
    final alert = sosAlert(
      at: DateTime.now(),
      message: message ?? '',
      notified: notified,
    );
    final batch = _db.batch();
    if (mail != null) {
      batch.set(
        _db
            .collection('caregiverNotifications')
            .doc(notificationIdFor(uid, alert.id)),
        <String, Object?>{
          ...sosNotificationData(
            patientUid: uid,
            patientName: patientName,
            caregiverEmail: mail,
            message: alert.message,
          ),
          'createdAt': FieldValue.serverTimestamp(),
        },
      );
    }
    batch.set(
      _db.collection('patients').doc(uid).collection('alerts').doc(alert.id),
      <String, Object?>{
        ...alertToData(alert),
        'createdAt': FieldValue.serverTimestamp(),
      },
    );
    try {
      await batch.commit();
    } on FirebaseException catch (e) {
      throw AppException.of(e);
    }
    return notified;
  }

  @override
  void dispose() {
    _sub?.cancel();
    super.dispose();
  }
}

/// Hands a shared notifier down the tree and rebuilds dependents when it changes.
class AppScope<T extends Listenable> extends InheritedNotifier<T> {
  const AppScope({super.key, required T super.notifier, required super.child});

  /// Use in build methods (rebuilds on change).
  static T of<T extends Listenable>(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<AppScope<T>>()!.notifier!;

  /// Use in callbacks (no rebuild dependency).
  static T read<T extends Listenable>(BuildContext context) =>
      context.getInheritedWidgetOfExactType<AppScope<T>>()!.notifier!;
}

extension AppStateX on BuildContext {
  AppSettings get settings => AppScope.of<AppSettings>(this);
  SensorSession get sensor => AppScope.of<SensorSession>(this);
  MealLog get meals => AppScope.of<MealLog>(this);
  AuthSession get auth => AppScope.of<AuthSession>(this);
  AlertInbox get inbox => AppScope.of<AlertInbox>(this);
  ReminderList get reminders => AppScope.of<ReminderList>(this);
  CaregiverAssignment get caregiver => AppScope.of<CaregiverAssignment>(this);
  WeightData get weights => AppScope.of<WeightData>(this);
}
