/// Finding the Mi Smart Scale 2 over Bluetooth and following one weigh-in.
///
/// [ScaleScanner] hides the Bluetooth plugin (flutter_blue_plus), so [ScaleSession]
/// and the screen can be tested with a fake scanner. Nothing connects to the scale:
/// the weight is read from its advertisements (see mi_scale.dart).
///
/// Reliability (seen on a real phone, OPPO CPH2219 / Android 13): Android can silently
/// stop delivering results to a running scan ("Moving scan client to opportunistic"),
/// and ignores a scan started more than 5 times in 30 seconds. So the session restarts
/// a scan that has heard nothing from the scale for a while, the scanner spaces scan
/// starts out, and every step is logged ([scaleLog]) so a failed attempt can be read
/// in `adb logcat`.
library;

import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart' show PlatformException;
import 'package:flutter_blue_plus/flutter_blue_plus.dart';

import 'mi_scale.dart';
import 'repositories.dart';
import 'weight.dart';

/// Diagnostics of the scale flow (scan start and stop, adverts, packet checks, decoded
/// weights, steadiness, timeouts, errors). Printed as `[Scale] ...` in debug builds
/// only; tests may replace it to read the log. Never logs who the patient is.
void Function(String message) scaleLog = (m) {
  if (kDebugMode) debugPrint('[Scale] $m');
};

/// A device id shortened for the log (the scale's address is not personal data, but
/// the log does not need all of it).
String shortId(String id) =>
    id.length <= 5 ? id : '…${id.substring(id.length - 5)}';

/// Why a scan could not run.
enum ScaleScanError {
  /// This device has no Bluetooth LE.
  unsupported,
  bluetoothOff,

  /// The patient refused the Bluetooth (or, Android 11 and older, location) permission.
  permissionDenied,

  /// Android asked for Location services to be on.
  locationOff,

  /// Anything else.
  failed,
}

class ScaleScanException implements Exception {
  const ScaleScanException(this.kind, [this.detail]);
  final ScaleScanError kind;
  final String? detail;

  @override
  String toString() => 'ScaleScanException($kind, $detail)';
}

/// The 181D service data of one advertisement, and which device sent it.
class ScaleAdvertEvent {
  const ScaleAdvertEvent(this.deviceId, this.data, this.at);
  final String deviceId;
  final List<int> data;
  final DateTime at;
}

abstract class ScaleScanner {
  /// Every advertisement that carries 181D service data, one by one (duplicates
  /// included), until [stop]. Errors are [ScaleScanException]s.
  Stream<ScaleAdvertEvent> scan();

  Future<void> stop();

  /// Asks the system to switch Bluetooth on (Android shows its own dialog). True when
  /// it is on afterwards. Scanners that cannot ask answer false.
  Future<bool> requestBluetoothOn() async => false;
}

/// The real scanner, on flutter_blue_plus.
class BluePlusScaleScanner implements ScaleScanner {
  static final _service = Guid(kMiScaleServiceUuid);

  /// Android ignores (without an error) the 6th scan an app starts within 30 seconds.
  /// Starts are spaced so that never happens, also across scanner instances.
  static const _maxStarts = 4, _startWindow = Duration(seconds: 30);
  static final _starts = <DateTime>[];

  StreamController<ScaleAdvertEvent>? _out;
  StreamSubscription<List<ScanResult>>? _results;
  StreamSubscription<BluetoothAdapterState>? _adapter;
  Timer? _heartbeat;
  int _seen = 0, _with181d = 0;

  @override
  Stream<ScaleAdvertEvent> scan() {
    final out = StreamController<ScaleAdvertEvent>();
    _out = out;
    out.onListen = () => _start(out);
    // only this scan's own listener stops the radio: a late cancel of an older
    // scan must never stop a newer one
    out.onCancel = () => identical(_out, out) ? stop() : null;
    return out.stream;
  }

  /// Waits until one more scan start is allowed.
  static Future<void> _spaceStarts() async {
    final now = DateTime.now();
    _starts.removeWhere((t) => now.difference(t) > _startWindow);
    if (_starts.length >= _maxStarts) {
      final wait = _startWindow - now.difference(_starts.first);
      scaleLog(
        'scan start delayed ${wait.inMilliseconds} ms (Android limit: 5 starts / 30 s)',
      );
      await Future<void>.delayed(wait);
      _starts.removeWhere((t) => DateTime.now().difference(t) > _startWindow);
    }
    _starts.add(DateTime.now());
  }

  Future<void> _start(StreamController<ScaleAdvertEvent> out) async {
    void fail(ScaleScanError kind, [String? detail]) {
      scaleLog('scan error: ${kind.name}${detail == null ? '' : ' ($detail)'}');
      if (!out.isClosed) {
        out.addError(ScaleScanException(kind, detail));
        out.close();
      }
    }

    // Stopped (or a newer scan started) while waiting: never start an orphan scan.
    bool gone() => out.isClosed || !identical(_out, out);
    try {
      if (!await FlutterBluePlus.isSupported) {
        return fail(ScaleScanError.unsupported);
      }
      if (gone()) return;
      // The first state can be "unknown" for a moment (iOS); wait for a real one.
      final state = await FlutterBluePlus.adapterState
          .where((s) => s != BluetoothAdapterState.unknown)
          .first
          .timeout(
            const Duration(seconds: 3),
            onTimeout: () => BluetoothAdapterState.unknown,
          );
      if (gone()) return;
      scaleLog('adapter: ${state.name}');
      if (state == BluetoothAdapterState.unauthorized) {
        return fail(ScaleScanError.permissionDenied);
      }
      if (state == BluetoothAdapterState.unavailable) {
        return fail(ScaleScanError.unsupported);
      }
      if (state == BluetoothAdapterState.off ||
          state == BluetoothAdapterState.turningOff) {
        return fail(ScaleScanError.bluetoothOff);
      }
      await _spaceStarts();
      if (gone()) return;
      _seen = 0;
      _with181d = 0;
      _results = FlutterBluePlus.onScanResults.listen((list) {
        for (final r in list) {
          _seen++;
          final data = r.advertisementData.serviceData[_service];
          if (data == null) continue;
          _with181d++;
          if (!out.isClosed) {
            out.add(ScaleAdvertEvent(r.device.remoteId.str, data, r.timeStamp));
          }
        }
      }, onError: (Object e) => fail(classify(e).kind, '$e'));
      // Bluetooth switched off during the scan: say so instead of "not found".
      _adapter = FlutterBluePlus.adapterState.listen((s) {
        if (s == BluetoothAdapterState.off ||
            s == BluetoothAdapterState.turningOff) {
          fail(ScaleScanError.bluetoothOff, 'switched off during the scan');
        }
      });
      // A heartbeat in the log: whether the radio still hears anything at all
      // (0 adverts while other devices are around means Android stopped the scan).
      _heartbeat = Timer.periodic(const Duration(seconds: 5), (_) {
        scaleLog(
          'scan alive: $_seen adverts heard, $_with181d with 181D service data',
        );
      });
      // No OS-level filter: the 181D data is filtered above, which works the same
      // on Android and iOS. continuousUpdates + oneByOne deliver every advertisement,
      // also repeats of the same bytes: the steady check needs them (without
      // continuousUpdates, Android drops identical repeats).
      scaleLog('scan start (low latency, unfiltered, every advert)');
      await FlutterBluePlus.startScan(
        continuousUpdates: true,
        oneByOne: true,
        // Location services are needed only on Android 11 and older; checking them
        // here would also block Android 12+, which scans with neverForLocation.
        androidCheckLocationServices: false,
      );
      // stopped while the scan was starting (and no newer scan): stop the radio too
      if (_out == null) await stop();
    } catch (e) {
      final ex = classify(e);
      fail(ex.kind, ex.detail);
    }
  }

  @override
  Future<void> stop() async {
    _heartbeat?.cancel();
    _heartbeat = null;
    final results = _results, adapter = _adapter;
    _results = null;
    _adapter = null;
    final out = _out;
    _out = null;
    if (out != null && !out.isClosed) unawaited(out.close());
    try {
      if (FlutterBluePlus.isScanningNow) {
        scaleLog('scan stop ($_seen adverts heard, $_with181d with 181D)');
        await FlutterBluePlus.stopScan();
      }
    } catch (_) {
      // stopping a scan that the system already ended
    }
    await results?.cancel();
    await adapter?.cancel();
  }

  @override
  Future<bool> requestBluetoothOn() async {
    try {
      scaleLog('asking the system to switch Bluetooth on');
      await FlutterBluePlus.turnOn();
      return FlutterBluePlus.adapterStateNow == BluetoothAdapterState.on;
    } catch (e) {
      scaleLog('switching Bluetooth on failed: $e');
      return false;
    }
  }

  /// Sorts a plugin error into what the screen can tell the patient. The Android
  /// side reports permissions, a switched-off adapter and location as text.
  @visibleForTesting
  static ScaleScanException classify(Object e) {
    if (e is ScaleScanException) return e;
    final text = switch (e) {
      PlatformException(:final message, :final code) => '$code $message',
      FlutterBluePlusException(:final description, :final function) =>
        '$function $description',
      _ => '$e',
    }.toLowerCase();
    if (text.contains('permission')) {
      return ScaleScanException(ScaleScanError.permissionDenied, text);
    }
    if (text.contains('must be turned on') || text.contains('adapter is off')) {
      return ScaleScanException(ScaleScanError.bluetoothOff, text);
    }
    if (text.contains('location')) {
      return ScaleScanException(ScaleScanError.locationOff, text);
    }
    if (text.contains('not support') || text.contains('unavailable')) {
      return ScaleScanException(ScaleScanError.unsupported, text);
    }
    return ScaleScanException(ScaleScanError.failed, text);
  }
}

/// Where the weigh-in is.
enum ScalePhase {
  /// Not scanning yet.
  ready,

  /// Scanning, no scale seen yet.
  searching,

  /// The scale is seen; the weight is 0 or still changing.
  measuring,

  /// A steady weight waits for the patient to confirm it (scanning has stopped,
  /// so the number cannot change under them).
  steady,

  /// The same weight as the reading just saved.
  alreadySaved,
  saving,
  saved,

  /// The scan ended (timeout) without seeing the scale.
  notFound,

  /// The patient cancelled the scan. Never shown as "not found".
  cancelled,

  /// The scan could not run: see [ScaleSession.error].
  failed,
}

/// What the screen tells the patient: one status per situation.
enum ScaleStatus {
  ready,
  searching,

  /// The scale is seen, nobody on it yet (weight 0).
  detected,

  /// The weight is coming in and still changing.
  receiving,

  /// The same weight came in again: nearly steady.
  holdStill,
  stabilized,
  saving,
  saved,
  alreadySaved,
  notFound,
  cancelled,
  bluetoothOff,
  permissionRequired,
  locationOff,
  unsupported,
  failed,
}

/// One weigh-in with the scale: scanning, following the weight, and saving it only
/// once it is steady and the patient confirms it.
///
/// Safe to repeat: every [start] stops the previous scan first, events from an older
/// scan are ignored, and timers never outlive their scan. A scan that hears nothing
/// from the scale for [restartAfter] is restarted (Android may have stopped
/// delivering results to it).
class ScaleSession extends ChangeNotifier {
  ScaleSession(
    this._scanner, {
    MiScaleTracker? tracker,
    this.findTimeout = const Duration(seconds: 45),
    this.restartAfter = const Duration(seconds: 12),
    this.scanLimit = const Duration(minutes: 3),
    DateTime Function()? now,
  }) : _tracker = tracker ?? MiScaleTracker(),
       _now = now ?? DateTime.now;

  final ScaleScanner _scanner;
  final MiScaleTracker _tracker;
  final DateTime Function() _now;

  /// How long to look for the scale before [ScalePhase.notFound].
  final Duration findTimeout;

  /// A scan that heard nothing valid from the scale for this long is restarted.
  final Duration restartAfter;

  /// The longest a scan runs, even with the scale in sight.
  final Duration scanLimit;

  ScalePhase _phase = ScalePhase.ready;
  ScaleScanError? _error;
  ScaleSample? _sample;
  int? _lastRaw;
  bool _repeat = false;
  String? _deviceId;
  WeightReading? _saved;
  Object? _saveError;
  DateTime? _steadyAt;
  StreamSubscription<ScaleAdvertEvent>? _sub;
  Timer? _findTimer, _limitTimer, _watchdog;
  bool _disposed = false;

  /// Bumped by every scan (and stop): events of an older scan are dropped.
  int _generation = 0;

  /// Diagnostics of the current attempt (also in the log).
  int adverts = 0, rejected = 0, restarts = 0;

  ScalePhase get phase => _phase;
  ScaleScanError? get error => _error;

  /// The latest weight seen (live while measuring, the confirmed value when steady).
  /// Null until a valid advertisement of the scale arrived: no number is ever shown
  /// before that.
  double? get kg => _sample?.kg;
  MiScaleAdvert? get advert => _sample?.advert;
  WeightReading? get saved => _saved;

  /// When the reading became steady: the time it is saved with (also on a retry, so a
  /// retried save can never store a second copy).
  DateTime? get steadyAt => _steadyAt;

  /// Why the last save failed; null otherwise.
  Object? get saveError => _saveError;

  /// True while scan results are being followed.
  bool get scanning =>
      _phase == ScalePhase.searching ||
      _phase == ScalePhase.measuring ||
      _phase == ScalePhase.alreadySaved;

  ScaleStatus get status => switch (_phase) {
    ScalePhase.ready => ScaleStatus.ready,
    ScalePhase.searching => ScaleStatus.searching,
    ScalePhase.measuring =>
      (kg ?? 0) == 0
          ? ScaleStatus.detected
          : _repeat
          ? ScaleStatus.holdStill
          : ScaleStatus.receiving,
    ScalePhase.steady => ScaleStatus.stabilized,
    ScalePhase.saving => ScaleStatus.saving,
    ScalePhase.saved => ScaleStatus.saved,
    ScalePhase.alreadySaved => ScaleStatus.alreadySaved,
    ScalePhase.notFound => ScaleStatus.notFound,
    ScalePhase.cancelled => ScaleStatus.cancelled,
    ScalePhase.failed => switch (_error) {
      ScaleScanError.bluetoothOff => ScaleStatus.bluetoothOff,
      ScaleScanError.permissionDenied => ScaleStatus.permissionRequired,
      ScaleScanError.locationOff => ScaleStatus.locationOff,
      ScaleScanError.unsupported => ScaleStatus.unsupported,
      _ => ScaleStatus.failed,
    },
  };

  void _set(ScalePhase p) {
    if (_phase != p) scaleLog('state: ${_phase.name} -> ${p.name}');
    _phase = p;
    if (!_disposed) notifyListeners();
  }

  /// Starts (or restarts) looking for the scale. Safe to call again at any time.
  Future<void> start() async {
    await _stopScan();
    if (_disposed) return;
    _tracker.restart();
    _error = null;
    _sample = null;
    _lastRaw = null;
    _repeat = false;
    _deviceId = null;
    _saveError = null;
    _steadyAt = null;
    adverts = 0;
    rejected = 0;
    restarts = 0;
    _set(ScalePhase.searching);
    _listen();
    _findTimer = Timer(findTimeout, () {
      if (_phase == ScalePhase.searching) {
        scaleLog(
          'timeout: no valid advert of the scale in ${findTimeout.inSeconds} s '
          '($adverts with 181D, $rejected rejected, $restarts restarts)',
        );
        _stopScan();
        _set(ScalePhase.notFound);
      }
    });
    _limitTimer = Timer(scanLimit, () {
      if (scanning) {
        scaleLog('scan limit reached (${scanLimit.inMinutes} min)');
        _stopScan();
        _set(_deviceId == null ? ScalePhase.notFound : ScalePhase.ready);
      }
    });
  }

  /// Subscribes to a new scan, for this generation only.
  void _listen() {
    final generation = ++_generation;
    _sub = _scanner.scan().listen(
      (e) {
        if (generation == _generation) _onAdvert(e);
      },
      onError: (Object e) {
        if (generation != _generation) return;
        _error = e is ScaleScanException ? e.kind : ScaleScanError.failed;
        _stopScan();
        _set(ScalePhase.failed);
      },
    );
    _armWatchdog();
  }

  /// Restarts the scan when the scale has not been heard for [restartAfter].
  void _armWatchdog() {
    _watchdog?.cancel();
    _watchdog = Timer(restartAfter, () async {
      if (!scanning || _disposed) return;
      restarts++;
      scaleLog(
        'no valid advert of the scale for ${restartAfter.inSeconds} s: '
        'restarting the scan (#$restarts)',
      );
      final old = _sub;
      _sub = null;
      _generation++;
      // a cancelled subscription delivers nothing more at once: no need to wait
      unawaited(old?.cancel());
      await _scanner.stop();
      if (scanning && !_disposed && _sub == null) _listen();
    });
  }

  void _onAdvert(ScaleAdvertEvent e) {
    if (!scanning) return;
    adverts++;
    final parsed = parseMiScale(e.data);
    if (!parsed.ok) {
      rejected++;
      // the first few rejections are enough to diagnose a format problem
      if (rejected <= 3) {
        scaleLog(
          'advert from ${shortId(e.deviceId)} rejected: ${parsed.error!.name} '
          '(${e.data.length} bytes)',
        );
      }
      return;
    }
    // follow the first scale seen, so two scales in one room never mix
    if (_deviceId == null) {
      _deviceId = e.deviceId;
      scaleLog('scale detected: ${shortId(e.deviceId)} (181D, 10 bytes)');
    }
    if (e.deviceId != _deviceId) return;
    _findTimer?.cancel();
    _armWatchdog();
    final a = parsed.advert!;
    final sample = _tracker.add(a, e.at);
    _repeat = a.rawWeight == _lastRaw;
    if (a.rawWeight != _lastRaw) {
      scaleLog(
        'weight ${kgText(a.kg)} kg (flags 0x${a.flags.toRadixString(16)}) -> ${sample.state.name}',
      );
    }
    _lastRaw = a.rawWeight;
    _sample = sample;
    switch (sample.state) {
      case ScaleReadingState.steady:
        _steadyAt = _now();
        scaleLog(
          'stabilized at ${kgText(a.kg)} kg: waiting for the patient to confirm',
        );
        _stopScan();
        _set(ScalePhase.steady);
      case ScaleReadingState.alreadySaved:
        _set(ScalePhase.alreadySaved);
      case ScaleReadingState.empty || ScaleReadingState.measuring:
        _set(ScalePhase.measuring);
    }
  }

  /// Saves the steady weight the patient confirmed, with [heightCm] (optional).
  /// Returns the saved reading, or null when nothing was saved (the reading is kept:
  /// [saveError] says why, and calling again retries the very same weigh-in).
  Future<WeightReading?> confirm(
    WeightRepository repo, {
    double? heightCm,
  }) async {
    final sample = _sample;
    if (_phase != ScalePhase.steady || sample == null) return null;
    _saveError = null;
    _set(ScalePhase.saving);
    final reading = scaleReading(
      sample.advert,
      at: _steadyAt ?? _now(),
      heightCm: heightCm,
    );
    try {
      // null: this exact weigh-in is already stored (an earlier try reached the
      // server): it is saved, not a second copy
      final saved =
          await repo.add(reading) ?? reading.withId(weightReadingId(reading));
      _tracker.markSaved(sample.advert);
      _saved = saved;
      scaleLog('saved');
      _set(ScalePhase.saved);
      return saved;
    } catch (e) {
      scaleLog('save failed: ${e.runtimeType}');
      _saveError = e;
      _set(ScalePhase.steady);
      return null;
    }
  }

  /// The patient does not want this value: look again.
  Future<void> discard() => start();

  /// Cancels the scan: nothing is saved, and the scan never ends as "not found".
  /// The status changes at once; the radio stops right after.
  Future<void> stop() async {
    final wasScanning = scanning;
    final stopping =
        _stopScan(); // drops this scan's events and timers right away
    if (wasScanning) {
      scaleLog('scan cancelled by the patient');
      _set(ScalePhase.cancelled);
    }
    await stopping;
  }

  Future<void> _stopScan() async {
    _generation++;
    _findTimer?.cancel();
    _limitTimer?.cancel();
    _watchdog?.cancel();
    final sub = _sub;
    _sub = null;
    // a cancelled subscription delivers nothing more at once; its cancel() may
    // complete later, and nothing here waits for it
    unawaited(sub?.cancel());
    await _scanner.stop();
  }

  @override
  void dispose() {
    _disposed = true;
    _stopScan();
    super.dispose();
  }
}
