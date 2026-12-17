// The weight screens: weighing with the scale (permission, Bluetooth off, not found,
// steady reading, confirmation), manual entry, the history, and the Summary card.
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart' show PlatformException;
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/app_state.dart';
import 'package:patient_interface/common.dart';
import 'package:patient_interface/demo_data.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/repositories.dart';
import 'package:patient_interface/scale_scanner.dart';
import 'package:patient_interface/scale_screen.dart';
import 'package:patient_interface/theme.dart';
import 'package:patient_interface/weight.dart';
import 'package:patient_interface/weight_history_screen.dart';

import 'summary_period_test.dart' show Harness, inCard;
import 'weight_fakes.dart';

Repositories reposWith(WeightRepository weights) {
  final d = demoRepositories();
  return Repositories(
    reminders: d.reminders,
    glucose: d.glucose,
    alerts: d.alerts,
    doctorChat: d.doctorChat,
    instructions: d.instructions,
    prescriptions: d.prescriptions,
    doses: d.doses,
    weights: weights,
    entitlements: d.entitlements,
  );
}

Widget host(Widget home, FakeWeightRepository repo, WeightData data) =>
    RepositoryScope(
      repos: reposWith(repo),
      child: AppScope<WeightData>(
        notifier: data,
        child: MaterialApp(
          theme: buildTheme(Brightness.light),
          supportedLocales: L10n.supported,
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: home,
        ),
      ),
    );

Future<void> tall(WidgetTester tester) async {
  tester.view.physicalSize = const Size(1200, 4000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
}

void main() {
  final t0 = DateTime(2026, 12, 14, 8);
  DateTime ms(int n) => t0.add(Duration(milliseconds: n));

  group('ScaleScreen', () {
    late FakeScaleScanner scanner;
    late FakeWeightRepository repo;
    late WeightData data;

    setUp(() {
      scanner = FakeScaleScanner();
      repo = FakeWeightRepository();
      data = WeightData();
    });

    Future<void> open(WidgetTester tester, {Duration? find}) async {
      await tall(tester);
      final session = ScaleSession(
        scanner,
        findTimeout: find ?? const Duration(seconds: 30),
        now: () => t0,
      );
      await tester.pumpWidget(host(ScaleScreen(session: session), repo, data));
    }

    Future<void> start(WidgetTester tester) async {
      await tester.tap(find.text('Start weighing'));
      await tester.pump();
    }

    /// Ends the test with the screen gone, so no timer is left running.
    Future<void> close(WidgetTester tester) =>
        tester.pumpWidget(const SizedBox());

    testWidgets('permission denied: explains it and offers to try again', (
      tester,
    ) async {
      await open(tester);
      scanner.failNext = const ScaleScanException(
        ScaleScanError.permissionDenied,
      );
      await start(tester);
      await tester.pump();
      expect(find.text('Bluetooth permission required'), findsOneWidget);
      expect(find.text('Try again'), findsOneWidget);
      expect(find.text('Enter weight manually'), findsOneWidget);
      expect(repo.added, isEmpty);
      await close(tester);
    });

    testWidgets('Bluetooth off', (tester) async {
      await open(tester);
      scanner.failNext = const ScaleScanException(ScaleScanError.bluetoothOff);
      await start(tester);
      await tester.pump();
      expect(find.text('Bluetooth is turned off'), findsOneWidget);
      // turned on: trying again scans again
      await tester.tap(find.text('Try again'));
      await tester.pump();
      expect(find.text('Searching for your scale…'), findsOneWidget);
      expect(scanner.scans, 2);
      await close(tester);
    });

    testWidgets('scale not found after the timeout', (tester) async {
      await open(tester, find: const Duration(seconds: 5));
      await start(tester);
      expect(find.text('Searching for your scale…'), findsOneWidget);
      await tester.pump(const Duration(seconds: 6));
      expect(find.text('Scale not found'), findsOneWidget);
      expect(scanner.scanning, isFalse);
      await close(tester);
    });

    testWidgets('other 181D devices and broken packets are ignored', (
      tester,
    ) async {
      await open(tester, find: const Duration(seconds: 5));
      await start(tester);
      scanner.emit([1, 2, 3], t0); // wrong length
      scanner.emit(payloadFor(0xFFFF), t0); // above capacity
      await tester.pump(const Duration(seconds: 6));
      expect(find.text('Scale not found'), findsOneWidget);
      await close(tester);
    });

    testWidgets('a changing weight is shown but cannot be saved', (
      tester,
    ) async {
      await open(tester);
      await start(tester);
      var raw = 11000;
      for (var i = 0; i < 8; i++) {
        scanner.emit(payloadFor(raw += 40), ms(i * 500));
        await tester.pump();
      }
      expect(find.text('Receiving weight…'), findsOneWidget);
      expect(find.text('Save'), findsNothing);
      expect(repo.added, isEmpty);
      await close(tester);
    });

    testWidgets(
      'steady reading: shown, saved only after the patient confirms',
      (tester) async {
        await open(tester);
        await start(tester);
        for (var i = 0; i < 4; i++) {
          scanner.emit(kVerified, ms(i * 500));
          await tester.pump();
        }
        expect(find.text('Weight stabilized'), findsOneWidget);
        expect(find.text('56.35 kg', findRichText: true), findsOneWidget);
        expect(scanner.scanning, isFalse); // the value cannot change any more
        expect(repo.added, isEmpty); // nothing saved yet

        await tester.enterText(
          find.byKey(const ValueKey('scale-height')),
          '165',
        );
        await tester.pump();
        expect(find.text('BMI 20.7'), findsOneWidget);
        await tester.tap(find.text('Save'));
        await tester.pump();
        await tester.pump();

        expect(repo.added, hasLength(1));
        final r = repo.added.single;
        expect(r.source, kWeightSourceScale);
        expect(r.kg, 56.35);
        expect(r.heightCm, 165);
        expect(r.steady, isTrue);
        expect(r.raw, '22062cb2070101010f21');
        expect(data.latest!.kg, 56.35);
        expect(find.text('Weight saved'), findsOneWidget);
        await close(tester);
      },
    );

    testWidgets('the same weigh-in is not offered twice', (tester) async {
      await open(tester);
      await start(tester);
      for (var i = 0; i < 4; i++) {
        scanner.emit(kVerified, ms(i * 500));
        await tester.pump();
      }
      await tester.tap(find.text('Save'));
      await tester.pump();
      await tester.pump();
      // weigh again while the scale still advertises the same measurement
      await tester.tap(find.text('Weigh again'));
      await tester.pump();
      for (var i = 4; i < 12; i++) {
        scanner.emit(kVerified, ms(i * 500));
        await tester.pump();
      }
      expect(find.textContaining('Already saved.'), findsOneWidget);
      expect(find.text('Save'), findsNothing);
      expect(repo.added, hasLength(1));
      await close(tester);
    });

    testWidgets('a save that fails keeps the reading to try again', (
      tester,
    ) async {
      await open(tester);
      await start(tester);
      for (var i = 0; i < 4; i++) {
        scanner.emit(kVerified, ms(i * 500));
        await tester.pump();
      }
      await tester.enterText(find.byKey(const ValueKey('scale-height')), '165');
      repo.failWith = const AppException('error_network');
      await tester.tap(find.text('Save'));
      await tester.pump();
      await tester.pump();
      // compact line, not a banner; the reading and the height are kept
      expect(
        find.text('Not saved: no connection. Your reading is kept, try again.'),
        findsOneWidget,
      );
      expect(find.byType(ErrorBanner), findsNothing);
      expect(find.text('56.35 kg', findRichText: true), findsOneWidget);
      expect(find.text('165'), findsOneWidget);
      expect(repo.added, isEmpty);
      repo.failWith = null;
      await tester.tap(find.text('Try again'));
      await tester.pump();
      await tester.pump();
      expect(repo.added, hasLength(1));
      expect(repo.added.single.heightCm, 165);
      expect(repo.added.single.kg, 56.35);
      await close(tester);
    });

    testWidgets('an invalid height is not saved', (tester) async {
      await open(tester);
      await start(tester);
      for (var i = 0; i < 4; i++) {
        scanner.emit(kVerified, ms(i * 500));
        await tester.pump();
      }
      await tester.enterText(find.byKey(const ValueKey('scale-height')), '20');
      await tester.tap(find.text('Save'));
      await tester.pump();
      expect(repo.added, isEmpty);
      expect(find.text('Add your height to see your BMI.'), findsOneWidget);
      await close(tester);
    });
  });

  group('ScaleScreen layout', () {
    Widget screen(
      ScaleSession session, {
      Locale locale = const Locale('en'),
      Brightness brightness = Brightness.light,
    }) => RepositoryScope(
      repos: reposWith(FakeWeightRepository()),
      child: AppScope<WeightData>(
        notifier: WeightData(),
        child: MaterialApp(
          theme: buildTheme(brightness),
          locale: locale,
          supportedLocales: L10n.supported,
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: Builder(
            builder: (context) => Scaffold(
              body: TextButton(
                onPressed: () => Navigator.of(context).push(
                  MaterialPageRoute(
                    builder: (_) => ScaleScreen(session: session),
                  ),
                ),
                child: const Text('open'),
              ),
            ),
          ),
        ),
      ),
    );

    Future<void> open(WidgetTester tester, Widget app) async {
      // a phone-sized screen, so overflows would show
      tester.view.physicalSize = const Size(1080, 2400);
      tester.view.devicePixelRatio = 2.75;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(app);
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();
    }

    testWidgets('introduction: Ready to scan, how it works, tips, Start', (
      tester,
    ) async {
      await open(tester, screen(ScaleSession(FakeScaleScanner())));
      expect(find.text('Mi Smart Scale 2'), findsOneWidget); // app bar
      expect(find.text('Ready to scan'), findsOneWidget);
      expect(
        find.text('Tap “Start weighing”, then step on the scale.'),
        findsOneWidget,
      );
      expect(
        find.text(
          'Your weight comes from the scale by Bluetooth. It is saved only after you confirm it.',
        ),
        findsOneWidget,
      );
      expect(find.text('Put the scale on a flat, hard floor'), findsOneWidget);
      expect(find.text('Set the scale to kg'), findsOneWidget);
      expect(find.text('Keep your phone near the scale'), findsOneWidget);
      // primary and secondary actions look different
      expect(
        find.widgetWithText(PrimaryButton, 'Start weighing'),
        findsOneWidget,
      );
      expect(
        find.widgetWithText(OutlinedButton, 'Enter weight manually'),
        findsOneWidget,
      );
      // compact instructions: 14 sp, not larger
      final tip = tester.widget<Text>(
        find.text('Put the scale on a flat, hard floor'),
      );
      expect(tip.style!.fontSize, 14);
    });

    testWidgets('searching: no weight before the scale sent one, Cancel', (
      tester,
    ) async {
      final scanner = FakeScaleScanner();
      final session = ScaleSession(scanner);
      await open(tester, screen(session));
      await tester.tap(find.text('Start weighing'));
      await tester.pump();
      expect(find.text('Searching for your scale…'), findsOneWidget);
      expect(find.text('Step on the scale now to wake it up.'), findsOneWidget);
      // no fake weight: dashes until a valid advert arrived
      expect(find.text('-- kg', findRichText: true), findsOneWidget);
      expect(find.text('0.0 kg', findRichText: true), findsNothing);
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      // the value is much larger than the instructions
      final value = tester.widget<Text>(find.byKey(const ValueKey('scale-kg')));
      final size =
          (value.textSpan! as TextSpan).children!.first.style!.fontSize!;
      expect(size, greaterThan(40));

      // the scale is seen (weight 0): "Scale detected", a real 0.0
      scanner.emit(payloadFor(0), t0);
      await tester.pump();
      expect(find.text('Scale detected'), findsOneWidget);
      expect(find.text('0.0 kg', findRichText: true), findsOneWidget);

      // Cancel scanning: stops, says nothing was saved, goes back
      await tester.tap(find.text('Cancel scanning'));
      await tester.pumpAndSettle();
      expect(scanner.scanning, isFalse);
      expect(session.phase, ScalePhase.cancelled);
      expect(find.text('Scan cancelled. Nothing was saved.'), findsOneWidget);
      expect(find.text('Searching for your scale…'), findsNothing);
      expect(find.text('open'), findsOneWidget);
    });

    testWidgets(
      'confirmation with the keyboard open: no overflow, Save reachable',
      (tester) async {
        final scanner = FakeScaleScanner();
        await open(tester, screen(ScaleSession(scanner, now: () => t0)));
        await tester.tap(find.text('Start weighing'));
        await tester.pump();
        for (var i = 0; i < 4; i++) {
          scanner.emit(kVerified, ms(i * 500));
          await tester.pump();
        }
        tester.view.physicalSize = const Size(360, 640);
        tester.view.devicePixelRatio = 1;
        tester.view.viewInsets = const FakeViewPadding(bottom: 280);
        addTearDown(tester.view.resetViewInsets);
        await tester.tap(find.byKey(const ValueKey('scale-height')));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        // focusing the height scrolls Save into view above the keyboard
        final save = find.text('Save').hitTestable();
        expect(save, findsOneWidget);
        expect(tester.getRect(save).bottom, lessThanOrEqualTo(640 - 280));
        await tester.pumpWidget(const SizedBox());
      },
    );

    testWidgets(
      'Arabic (right to left) and dark mode render without overflow',
      (tester) async {
        for (final (locale, brightness) in [
          (const Locale('ar'), Brightness.light),
          (const Locale('en'), Brightness.dark),
          (const Locale('ar'), Brightness.dark),
        ]) {
          final scanner = FakeScaleScanner();
          await open(
            tester,
            screen(
              ScaleSession(scanner, now: () => t0),
              locale: locale,
              brightness: brightness,
            ),
          );
          await tester.tap(find.byType(PrimaryButton));
          await tester.pump();
          for (var i = 0; i < 4; i++) {
            scanner.emit(kVerified, ms(i * 500));
            await tester.pump();
          }
          expect(find.text('56.35 kg', findRichText: true), findsOneWidget);
          final kg = tester.widget<Text>(
            find.byKey(const ValueKey('scale-kg')),
          );
          expect(
            kg.textDirection,
            TextDirection.ltr,
            reason: 'digits stay LTR',
          );
          if (locale.languageCode == 'ar') {
            expect(find.text('استقر الوزن'), findsOneWidget);
          }
          expect(tester.takeException(), isNull);
          await tester.pumpWidget(const SizedBox());
        }
      },
    );
  });

  group('manual entry', () {
    Future<WeightData> openSheet(
      WidgetTester tester,
      FakeWeightRepository repo, {
      WeightData? data,
    }) async {
      await tall(tester);
      final d = data ?? WeightData();
      await tester.pumpWidget(
        host(
          Builder(
            builder: (context) => Scaffold(
              body: TextButton(
                onPressed: () => showManualWeightSheet(context),
                child: const Text('open'),
              ),
            ),
          ),
          repo,
          d,
        ),
      );
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();
      return d;
    }

    Finder kg() => find.byKey(const ValueKey('weight-kg'));
    Finder height() => find.byKey(const ValueKey('weight-height'));

    testWidgets('validates the weight and the height', (tester) async {
      final repo = FakeWeightRepository();
      await openSheet(tester, repo);
      await tester.tap(find.text('Save'));
      await tester.pump();
      expect(find.text('Enter a weight between 2 and 300 kg.'), findsOneWidget);
      await tester.enterText(kg(), '400');
      await tester.tap(find.text('Save'));
      await tester.pump();
      expect(find.text('Enter a weight between 2 and 300 kg.'), findsOneWidget);
      await tester.enterText(kg(), '70');
      await tester.enterText(height(), '20');
      await tester.tap(find.text('Save'));
      await tester.pump();
      expect(
        find.text('Enter a height between 50 and 250 cm, or leave it empty.'),
        findsOneWidget,
      );
      expect(repo.added, isEmpty);
    });

    testWidgets('BMI preview, then saved as a manual reading', (tester) async {
      final repo = FakeWeightRepository();
      final data = await openSheet(tester, repo);
      await tester.enterText(kg(), '70');
      await tester.pump();
      expect(find.text('Add your height to see your BMI.'), findsOneWidget);
      await tester.enterText(height(), '175');
      await tester.pump();
      expect(find.text('BMI 22.9'), findsOneWidget);
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();
      final r = repo.added.single;
      expect(r.source, kWeightSourceManual);
      expect(r.kg, 70);
      expect(r.heightCm, 175);
      expect(r.steady, isNull);
      expect(data.latest!.id, r.id);
      expect(find.text('Weight saved.'), findsOneWidget);
    });

    testWidgets('height is optional, prefilled with the last one', (
      tester,
    ) async {
      final repo = FakeWeightRepository([
        weight('a', DateTime(2026, 12, 1), 71, heightCm: 172),
      ]);
      final data = WeightData();
      await data.load(repo);
      await openSheet(tester, repo, data: data);
      expect(find.text('172'), findsOneWidget);
      await tester.enterText(height(), '');
      await tester.enterText(kg(), '70.2');
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();
      expect(repo.added.single.heightCm, isNull);
    });

    testWidgets('offline: compact message, values kept, Try again saves', (
      tester,
    ) async {
      final repo = FakeWeightRepository();
      await openSheet(tester, repo);
      await tester.enterText(kg(), '56');
      await tester.enterText(height(), '161');
      repo.failWith = const AppException('error_network');
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();
      expect(
        find.text('Not saved: no connection. Your reading is kept, try again.'),
        findsOneWidget,
      );
      expect(find.byType(ErrorBanner), findsNothing);
      expect(find.text('56'), findsOneWidget);
      expect(find.text('161'), findsOneWidget);
      expect(find.text('BMI 21.6'), findsOneWidget);
      expect(repo.added, isEmpty);
      repo.failWith = null;
      await tester.tap(find.text('Try again'));
      await tester.pumpAndSettle();
      expect(repo.added.single.kg, 56);
      expect(repo.added.single.heightCm, 161);
      expect(find.text('Enter weight'), findsNothing); // the sheet closed
    });

    testWidgets('keyboard open on a small phone: no overflow, actions visible', (
      tester,
    ) async {
      final repo = FakeWeightRepository();
      await openSheet(tester, repo);
      // a small 360 x 640 phone with the number keyboard taking 280 dp
      tester.view.physicalSize = const Size(360, 640);
      tester.view.devicePixelRatio = 1;
      tester.view.viewInsets = const FakeViewPadding(bottom: 280);
      addTearDown(tester.view.resetViewInsets);
      await tester.enterText(kg(), '56');
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      // the fields scroll above the pinned actions: bring Height into view and type
      await tester.ensureVisible(height());
      await tester.pumpAndSettle();
      await tester.tap(height().hitTestable());
      await tester.enterText(height(), '161');
      await tester.pumpAndSettle();
      // the same error as on the phone: still no overflow
      repo.failWith = const AppException('error_network');
      await tester.tap(find.text('Save').hitTestable());
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      const keyboardTop = 640.0 - 280;
      for (final label in ['Try again', 'Cancel']) {
        final f = find.text(label).hitTestable();
        expect(f, findsOneWidget, reason: label);
        expect(
          tester.getRect(f).bottom,
          lessThanOrEqualTo(keyboardTop),
          reason: label,
        );
      }
      expect(
        find.byKey(const ValueKey('weight-save-error')).hitTestable(),
        findsOneWidget,
      );
    });

    testWidgets('the time is set automatically and shown, not asked for', (
      tester,
    ) async {
      final repo = FakeWeightRepository();
      final before = DateTime.now();
      await openSheet(tester, repo);
      expect(find.byKey(const ValueKey('weight-time')), findsOneWidget);
      expect(find.textContaining('(set automatically)'), findsOneWidget);
      expect(find.text('Measured at'), findsNothing); // no picker any more
      await tester.enterText(kg(), '70');
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();
      final at = repo.added.single.at;
      expect(at.isUtc, isFalse, reason: 'the phone local time');
      expect(at.isBefore(before.subtract(const Duration(seconds: 1))), isFalse);
      expect(at.isAfter(DateTime.now()), isFalse);
    });

    testWidgets('a decimal comma or Arabic digits keep their value', (
      tester,
    ) async {
      final repo = FakeWeightRepository();
      await openSheet(tester, repo);
      await tester.enterText(kg(), '56,5');
      await tester.pump();
      expect(find.text('56.5'), findsOneWidget, reason: 'never 565');
      await tester.enterText(height(), '١٦٥');
      await tester.pump();
      expect(find.text('165'), findsOneWidget);
      expect(find.text('BMI 20.8'), findsOneWidget);
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();
      expect(repo.added.single.kg, 56.5);
      expect(repo.added.single.heightCm, 165);
    });

    testWidgets('a retry after a lost answer stores the weight once', (
      tester,
    ) async {
      final repo = FakeWeightRepository()
        ..failAfterStore = const AppException('error_network');
      final data = await openSheet(tester, repo);
      await tester.enterText(kg(), '70');
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();
      expect(find.text('Try again'), findsOneWidget);
      await tester.tap(find.text('Try again'));
      await tester.pumpAndSettle();
      expect(repo.all, hasLength(1));
      expect(find.text('Enter weight'), findsNothing); // closed: saved
      expect(data.latest!.kg, 70);
    });

    testWidgets('cancel saves nothing', (tester) async {
      final repo = FakeWeightRepository();
      await openSheet(tester, repo);
      await tester.enterText(kg(), '70');
      await tester.tap(find.text('Cancel'));
      await tester.pumpAndSettle();
      expect(repo.added, isEmpty);
      expect(find.text('Enter weight'), findsNothing);
    });
  });

  group('WeightHistoryScreen', () {
    Future<void> open(WidgetTester tester, FakeWeightRepository repo) async {
      await tall(tester);
      await tester.pumpWidget(
        host(const WeightHistoryScreen(), repo, WeightData()),
      );
    }

    testWidgets('loading, then the empty state', (tester) async {
      final repo = FakeWeightRepository()..gate = Completer<void>();
      await open(tester, repo);
      await tester.pump();
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      repo.gate!.complete();
      repo.gate = null;
      await tester.pumpAndSettle();
      expect(find.text('No weight records yet'), findsOneWidget);
      expect(find.text('Weigh in'), findsWidgets);
    });

    testWidgets('an error with retry', (tester) async {
      final repo = FakeWeightRepository()
        ..failWith = const AppException('error_network');
      await open(tester, repo);
      await tester.pumpAndSettle();
      expect(find.text('Try again'), findsOneWidget);
      repo.failWith = null;
      await tester.tap(find.text('Try again'));
      await tester.pumpAndSettle();
      expect(find.text('No weight records yet'), findsOneWidget);
    });

    testWidgets('each reading: weight, height, BMI, source and time', (
      tester,
    ) async {
      final repo = FakeWeightRepository([
        weight(
          's',
          DateTime(2026, 12, 2, 7, 30),
          56.35,
          heightCm: 165,
          source: kWeightSourceScale,
        ),
        weight('m', DateTime(2026, 12, 1, 9), 70),
      ]);
      await open(tester, repo);
      await tester.pumpAndSettle();
      expect(find.text('56.35 kg', findRichText: true), findsOneWidget);
      expect(
        find.text('Mi Smart Scale 2 · Height 165 cm · BMI 20.7'),
        findsOneWidget,
      );
      expect(find.text('70.0 kg', findRichText: true), findsOneWidget);
      expect(find.text('Manual'), findsOneWidget);
      expect(find.text('7:30 AM'), findsOneWidget);
      expect(find.text('2 records'), findsOneWidget);
    });
  });

  group('Summary weight card', () {
    Future<Harness> pump(
      WidgetTester tester,
      List<WeightReading> stored,
    ) async {
      final h = Harness(const []);
      await h.load();
      await h.weights.load(FakeWeightRepository(stored));
      await h.pump(tester);
      return h;
    }

    testWidgets('no weight yet: dashes and the two actions', (tester) async {
      await pump(tester, const []);
      expect(inCard('Weight', '-- kg'), findsNWidgets(2));
      expect(find.text('No weight recorded yet.'), findsOneWidget);
      expect(find.text('Weigh in'), findsOneWidget);
      expect(find.text('Enter weight'), findsOneWidget);
      // never invented: no body fat
      expect(find.text('Body fat'), findsNothing);
    });

    testWidgets('latest weight, change, BMI and height', (tester) async {
      await pump(tester, [
        weight('a', DateTime(2026, 12, 1, 8), 71, heightCm: 172),
        weight(
          'b',
          DateTime(2026, 12, 8, 8),
          70.5,
          heightCm: 172,
          source: kWeightSourceScale,
        ),
      ]);
      expect(inCard('Weight', '70.5 kg'), findsOneWidget);
      expect(inCard('Weight', '−0.5 kg'), findsOneWidget);
      expect(inCard('Weight', '23.8'), findsOneWidget);
      expect(inCard('Weight', '172 cm'), findsOneWidget);
      expect(find.textContaining('Mi Smart Scale 2'), findsWidgets);
    });

    testWidgets('one reading without height: no change, no BMI', (
      tester,
    ) async {
      await pump(tester, [weight('a', DateTime(2026, 12, 8, 8), 70.5)]);
      expect(inCard('Weight', '70.5 kg'), findsOneWidget);
      expect(inCard('Weight', '-- kg'), findsOneWidget); // change
      expect(inCard('Weight', '-- cm'), findsOneWidget);
    });
  });

  group('BluePlusScaleScanner.classify (plugin errors)', () {
    ScaleScanError kind(Object e) => BluePlusScaleScanner.classify(e).kind;

    test('the Android plugin\'s texts become what the screen explains', () {
      expect(
        kind(
          PlatformException(
            code: 'startScan',
            message:
                'Permission android.permission.BLUETOOTH_SCAN required to scan devices',
          ),
        ),
        ScaleScanError.permissionDenied,
      );
      expect(
        kind(
          PlatformException(
            code: 'startScan',
            message: 'Bluetooth must be turned on',
          ),
        ),
        ScaleScanError.bluetoothOff,
      );
      expect(
        kind(
          PlatformException(
            code: 'startScan',
            message: 'Location services are required for Bluetooth scan',
          ),
        ),
        ScaleScanError.locationOff,
      );
      expect(
        kind(
          PlatformException(
            code: 'bluetoothUnavailable',
            message: 'the device does not support bluetooth',
          ),
        ),
        ScaleScanError.unsupported,
      );
      expect(kind(StateError('weird')), ScaleScanError.failed);
    });
  });

  testWidgets('Bluetooth off: "Turn on Bluetooth" asks, then scans', (
    tester,
  ) async {
    await tall(tester);
    final scanner = FakeScaleScanner()
      ..failNext = const ScaleScanException(ScaleScanError.bluetoothOff);
    await tester.pumpWidget(
      host(
        ScaleScreen(scanner: scanner, session: ScaleSession(scanner)),
        FakeWeightRepository(),
        WeightData(),
      ),
    );
    await tester.tap(find.text('Start weighing'));
    await tester.pump();
    await tester.pump();
    expect(find.text('Bluetooth is turned off'), findsOneWidget);
    await tester.tap(find.text('Turn on Bluetooth'));
    await tester.pump();
    await tester.pump();
    expect(scanner.turnOnRequests, 1);
    expect(scanner.scans, 2);
    expect(find.text('Searching for your scale…'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('location off and unsupported are explained', (tester) async {
    await tall(tester);
    for (final (error, title) in [
      (ScaleScanError.locationOff, 'Location is off'),
      (ScaleScanError.unsupported, 'Bluetooth isn’t available'),
      (ScaleScanError.failed, 'Couldn’t scan for the scale'),
    ]) {
      final scanner = FakeScaleScanner()..failNext = ScaleScanException(error);
      await tester.pumpWidget(
        host(
          ScaleScreen(key: UniqueKey(), session: ScaleSession(scanner)),
          FakeWeightRepository(),
          WeightData(),
        ),
      );
      await tester.tap(find.text('Start weighing'));
      await tester.pump();
      await tester.pump();
      expect(find.text(title), findsOneWidget, reason: '$error');
      await tester.pumpWidget(const SizedBox());
    }
  });
}
