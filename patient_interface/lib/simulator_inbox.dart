/// Readings made by the sensor simulator (the `sensor_simulator` page).
///
/// The page only stores a value marked `source: simulator`. While the app is
/// open this gives each one the same alerts as a reading the patient enters.
/// Only for test accounts.
library;

import 'dart:async';

import 'models.dart';

/// The `source` the sensor simulator writes.
const String kSimulatorSource = 'simulator';

class SimulatorInbox {
  SimulatorInbox({
    required this.isTestAccount,
    required this.readings,
    required this.raiseAlert,
    required this.onNew,
  });

  /// Whether the signed-in account is marked `testAccount` in its profile.
  final Future<bool> Function() isTestAccount;

  /// The patient's newest stored readings, sent again after every change.
  final Stream<List<GlucoseReading>> Function() readings;

  /// Stores the alert a reading raises (and notifies the caregiver). Null when
  /// it raises none or was alerted before.
  final Future<AlertItem?> Function(GlucoseReading reading) raiseAlert;

  /// Called with the simulator readings not seen yet since sign-in, newest
  /// first, and the alerts they raised. [live] is false for the ones already
  /// stored when the app started listening.
  final void Function(
    List<GlucoseReading> readings,
    List<AlertItem> alerts,
    bool live,
  )
  onNew;

  StreamSubscription<List<GlucoseReading>>? _sub;
  final Set<String> _seen = {};
  Future<void> _queue = Future<void>.value();

  // Bumped by every stop, so work of an earlier sign-in is dropped.
  int _generation = 0;

  /// Starts listening. Does nothing unless this is a test account.
  Future<void> start() async {
    stop();
    final generation = _generation;
    try {
      if (!await isTestAccount()) return;
    } catch (_) {
      return; // the profile could not be read: stay off until the next sign-in
    }
    if (generation != _generation) return;
    var first = true;
    _sub = readings().listen((list) {
      final live = !first;
      first = false;
      final fresh = <GlucoseReading>[
        for (final r in list)
          if (r.source == kSimulatorSource && _seen.add(r.id)) r,
      ];
      if (fresh.isEmpty) return;
      // one batch at a time, so a reading is never alerted twice
      _queue = _queue
          .then((_) => _handle(fresh, live, generation))
          .catchError((Object _) {});
    }, onError: (Object _) {});
  }

  Future<void> _handle(
    List<GlucoseReading> fresh,
    bool live,
    int generation,
  ) async {
    final alerts = <AlertItem>[];
    // oldest first, in the order the readings were taken
    for (final r in fresh.reversed) {
      if (generation != _generation) return;
      try {
        final alert = await raiseAlert(r);
        if (alert != null) alerts.add(alert);
      } catch (_) {
        _seen.remove(r.id); // try again after the next change
      }
    }
    if (generation == _generation) onNew(fresh, alerts, live);
  }

  /// Stops listening (sign-out).
  void stop() {
    _generation++;
    _sub?.cancel();
    _sub = null;
    _seen.clear();
  }
}
