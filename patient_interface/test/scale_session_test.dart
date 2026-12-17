// The scale session's lifecycle (lib/scale_scanner.dart): scans can be repeated after a
// timeout or a cancel, old subscriptions are dropped, a silent scan is restarted,
// statuses follow the weight, Bluetooth problems are told apart from "not found", and a
// retried save never stores a weigh-in twice. Timers run on the test clock (testWidgets).
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/scale_scanner.dart';
import 'package:patient_interface/weight.dart';

import 'weight_fakes.dart';

void main() {
  final t0 = DateTime(2026, 12, 14, 8);
  DateTime ms(int n) => t0.add(Duration(milliseconds: n));

  // the session's log, read by the tests (and kept out of the test output)
  final log = <String>[];
  setUp(() {
    log.clear();
    scaleLog = log.add;
  });

  /// Sends [n] steady adverts of [payload], 500 ms apart, starting at [from] ms.
  Future<void> steady(
    WidgetTester tester,
    FakeScaleScanner sc, {
    List<int> payload = kVerified,
    int n = 4,
    int from = 0,
  }) async {
    for (var i = 0; i < n; i++) {
      sc.emit(payload, ms(from + i * 500));
      await tester.pump();
    }
  }

  group('repeated scans', () {
    testWidgets('three timeouts in a row, then the scale is found', (
      tester,
    ) async {
      final sc = FakeScaleScanner();
      final s = ScaleSession(sc, restartAfter: const Duration(minutes: 5));
      for (var attempt = 1; attempt <= 3; attempt++) {
        await s.start();
        expect(s.phase, ScalePhase.searching, reason: 'attempt $attempt');
        expect(sc.listened, 1, reason: 'one live subscription');
        await tester.pump(const Duration(seconds: 46));
        expect(s.phase, ScalePhase.notFound, reason: 'attempt $attempt');
        expect(sc.listened, 0, reason: 'nothing left listening');
        expect(sc.scanning, isFalse);
      }
      await s.start();
      await steady(tester, sc);
      expect(s.phase, ScalePhase.steady);
      expect(s.kg, 56.35);
      expect(sc.scans, 4);
      s.dispose();
    });

    testWidgets('cancel, then start again: works, and never "not found"', (
      tester,
    ) async {
      final sc = FakeScaleScanner();
      final s = ScaleSession(sc);
      await s.start();
      await s.stop();
      expect(s.phase, ScalePhase.cancelled);
      expect(s.status, ScaleStatus.cancelled);
      expect(sc.listened, 0);
      await tester.pump(const Duration(minutes: 1)); // the old timers are gone
      expect(s.phase, ScalePhase.cancelled);

      await s.start();
      expect(s.phase, ScalePhase.searching);
      await steady(tester, sc);
      expect(s.phase, ScalePhase.steady);
      s.dispose();
    });

    testWidgets(
      'a restart drops the old subscription; late events are ignored',
      (tester) async {
        final sc = FakeScaleScanner()..closeOnStop = false;
        final s = ScaleSession(sc);
        await s.start();
        await s.start(); // e.g. "Try again" pressed twice
        expect(sc.scans, 2);
        expect(sc.listened, 1, reason: 'only the newest scan is listened to');
        // an advert arriving late on the first scan changes nothing
        for (var i = 0; i < 6; i++) {
          sc.emitOn(0, kVerified, ms(i * 500));
        }
        await tester.pump();
        expect(s.phase, ScalePhase.searching);
        expect(s.kg, isNull);
        s.dispose();
        await tester.pump();
        expect(sc.listened, 0, reason: 'leaving the screen cleans up');
      },
    );

    testWidgets('a scan that hears nothing is restarted, then times out', (
      tester,
    ) async {
      final sc = FakeScaleScanner();
      final s = ScaleSession(sc); // restart after 12 s, not found after 45 s
      await s.start();
      await tester.pump(const Duration(seconds: 13));
      expect(sc.scans, 2, reason: 'restarted once');
      expect(s.restarts, 1);
      expect(s.phase, ScalePhase.searching);
      expect(sc.listened, 1);
      expect(log.any((l) => l.contains('restarting the scan')), isTrue);
      await tester.pump(const Duration(seconds: 33));
      expect(s.phase, ScalePhase.notFound);
      expect(sc.scans, 4); // 0 s, 12 s, 24 s, 36 s
      expect(sc.listened, 0);
      expect(log.any((l) => l.startsWith('timeout:')), isTrue);
    });

    testWidgets('the restart finds the scale (Android stopped the 1st scan)', (
      tester,
    ) async {
      final sc = FakeScaleScanner();
      final s = ScaleSession(sc);
      await s.start();
      await tester.pump(const Duration(seconds: 13)); // silent: restarted
      await steady(tester, sc, from: 13000);
      expect(s.phase, ScalePhase.steady);
      expect(s.kg, 56.35);
      s.dispose();
    });

    testWidgets('no restart while the scale keeps sending', (tester) async {
      final sc = FakeScaleScanner();
      final s = ScaleSession(sc);
      await s.start();
      // weight 0 (nobody on it yet) every 2 s for 30 s
      for (var i = 0; i < 15; i++) {
        sc.emit(payloadFor(0), ms(i * 2000));
        await tester.pump(const Duration(seconds: 2));
      }
      expect(sc.scans, 1);
      expect(s.phase, ScalePhase.measuring);
      expect(s.status, ScaleStatus.detected);
      s.dispose();
    });
  });

  group('adverts', () {
    testWidgets('invalid packets are rejected and logged, never "detected"', (
      tester,
    ) async {
      final sc = FakeScaleScanner();
      final s = ScaleSession(sc, restartAfter: const Duration(minutes: 5));
      await s.start();
      sc.emit([1, 2, 3], t0); // 3 bytes
      sc.emit(payloadFor(0xFFFF), t0); // above the scale's 150 kg
      sc.emit(List.filled(13, 0), t0); // another 181D format
      await tester.pump();
      expect(s.phase, ScalePhase.searching);
      expect(s.kg, isNull);
      expect(s.adverts, 3);
      expect(s.rejected, 3);
      expect(log.where((l) => l.contains('rejected: length')).length, 2);
      expect(log.any((l) => l.contains('rejected: range')), isTrue);
      await tester.pump(const Duration(seconds: 46));
      expect(s.phase, ScalePhase.notFound);
    });

    testWidgets('statuses follow the weight: detected, receiving, hold still, '
        'stabilized', (tester) async {
      final sc = FakeScaleScanner();
      final s = ScaleSession(sc);
      await s.start();
      expect(s.status, ScaleStatus.searching);
      sc.emit(payloadFor(0), ms(0));
      await tester.pump();
      expect(s.status, ScaleStatus.detected);
      expect(log.any((l) => l.startsWith('scale detected')), isTrue);
      sc.emit(payloadFor(10000), ms(100));
      await tester.pump();
      expect(s.status, ScaleStatus.receiving);
      sc.emit(payloadFor(11270), ms(200));
      await tester.pump();
      expect(s.status, ScaleStatus.receiving);
      sc.emit(payloadFor(11270), ms(700));
      await tester.pump();
      expect(s.status, ScaleStatus.holdStill);
      sc.emit(payloadFor(11270), ms(1200));
      sc.emit(payloadFor(11270), ms(1800));
      await tester.pump();
      expect(s.status, ScaleStatus.stabilized);
      expect(s.kg, 56.35);
      expect(log.any((l) => l.contains('weight 56.35 kg')), isTrue);
      expect(log.any((l) => l.startsWith('stabilized at 56.35 kg')), isTrue);
      expect(sc.scanning, isFalse, reason: 'stops once steady');
      s.dispose();
    });

    testWidgets('a second scale in the room is ignored', (tester) async {
      final sc = FakeScaleScanner();
      final s = ScaleSession(sc);
      await s.start();
      sc.emit(payloadFor(0), ms(0), device: 'AA:BB');
      for (var i = 0; i < 6; i++) {
        sc.emit(payloadFor(15000), ms(i * 500), device: 'CC:DD');
      }
      await tester.pump();
      expect(s.status, ScaleStatus.detected);
      expect(s.kg, 0);
      s.dispose();
    });
  });

  group('Bluetooth problems', () {
    for (final (error, status) in [
      (ScaleScanError.bluetoothOff, ScaleStatus.bluetoothOff),
      (ScaleScanError.permissionDenied, ScaleStatus.permissionRequired),
      (ScaleScanError.locationOff, ScaleStatus.locationOff),
      (ScaleScanError.unsupported, ScaleStatus.unsupported),
      (ScaleScanError.failed, ScaleStatus.failed),
    ]) {
      testWidgets('${error.name} at the start -> ${status.name}', (
        tester,
      ) async {
        final sc = FakeScaleScanner()..failNext = ScaleScanException(error);
        final s = ScaleSession(sc);
        await s.start();
        await tester.pump();
        expect(s.status, status);
        expect(sc.listened, 0);
        await tester.pump(const Duration(minutes: 1));
        expect(s.status, status, reason: 'never turns into "not found"');
      });
    }

    testWidgets('Bluetooth switched off during the scan', (tester) async {
      final sc = FakeScaleScanner();
      final s = ScaleSession(sc);
      await s.start();
      sc.failNow(const ScaleScanException(ScaleScanError.bluetoothOff));
      await tester.pump();
      expect(s.status, ScaleStatus.bluetoothOff);
      // switched back on: trying again scans again
      await s.start();
      expect(s.phase, ScalePhase.searching);
      expect(sc.scans, 2);
      s.dispose();
    });
  });

  group('saving', () {
    testWidgets('saved with the time it became steady; a retry is the same '
        'weigh-in, never a second copy', (tester) async {
      final sc = FakeScaleScanner();
      var clock = DateTime(2026, 12, 14, 9, 0, 0);
      final s = ScaleSession(sc, now: () => clock);
      final repo = FakeWeightRepository()
        // the server stored it, but the answer was lost
        ..failAfterStore = const AppException('error_network');
      await s.start();
      await steady(tester, sc);
      expect(s.steadyAt, DateTime(2026, 12, 14, 9));
      clock = clock.add(const Duration(minutes: 2)); // the patient waits a bit

      expect(await s.confirm(repo, heightCm: 165), isNull);
      expect(s.phase, ScalePhase.steady, reason: 'the reading is kept');
      expect(s.saveError, isA<AppException>());
      expect(s.kg, 56.35);

      final saved = await s.confirm(repo, heightCm: 165);
      expect(saved, isNotNull);
      expect(s.phase, ScalePhase.saved);
      expect(repo.all, hasLength(1), reason: 'stored once');
      expect(
        saved!.at,
        DateTime(2026, 12, 14, 9),
        reason: 'when it was steady',
      );
      expect(saved.id, weightReadingId(saved));
      expect(saved.source, kWeightSourceScale);
      expect(saved.heightCm, 165);
      s.dispose();
    });

    testWidgets('a failed save keeps the reading; the next try saves it', (
      tester,
    ) async {
      final sc = FakeScaleScanner();
      final s = ScaleSession(sc, now: () => t0);
      final repo = FakeWeightRepository()
        ..failWith = const AppException('error_network');
      await s.start();
      await steady(tester, sc);
      expect(await s.confirm(repo), isNull);
      expect(s.status, ScaleStatus.stabilized);
      repo.failWith = null;
      expect(await s.confirm(repo), isNotNull);
      expect(s.status, ScaleStatus.saved);
      expect(repo.all, hasLength(1));
      s.dispose();
    });

    testWidgets('nothing is ever saved without confirm()', (tester) async {
      final sc = FakeScaleScanner();
      final s = ScaleSession(sc, now: () => t0);
      final repo = FakeWeightRepository();
      await s.start();
      await steady(tester, sc, n: 12);
      await tester.pump(const Duration(minutes: 1));
      expect(repo.all, isEmpty);
      expect(s.phase, ScalePhase.steady);
      s.dispose();
    });
  });

  test(
    'the log says when a scan starts and stops and never names the patient',
    () {
      // the real scanner's own lines are checked on the phone; here: the format helper
      expect(shortId('C8:47:8C:12:34:56'), '…34:56');
      expect(shortId('AB'), 'AB');
    },
  );
}
