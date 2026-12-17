import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/app_state.dart';
import 'package:patient_interface/common.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/models.dart';
import 'package:patient_interface/repositories.dart';
import 'package:patient_interface/summary_screen.dart';
import 'package:patient_interface/theme.dart';

import 'glucose_trend_test.dart' show FakeGlucoseRepository, reading;

class _NoAlerts implements AlertRepository {
  @override
  Future<int> unreadCount() async => 0;
  @override
  dynamic noSuchMethod(Invocation invocation) => throw UnimplementedError();
}

/// 9 Dec 2026, 10:00 local time.
final today = DateTime(2026, 12, 9, 10);

GlucoseReading at(int month, int day, int hour, double v, [int minute = 0]) =>
    reading(
      '$month-$day-$hour-$minute',
      DateTime(2026, month, day, hour, minute),
      v,
    );

/// One reading in each range, so every range gives a different average.
final ranges = [
  at(12, 9, 8, 100), // today
  at(12, 9, 9, 250, 30), // today
  at(12, 8, 6, 20), // 7D
  at(12, 8, 7, 600), // 7D
  at(12, 3, 12, 150), // 7D (its first day)
  at(11, 30, 12, 130), // 14D
  at(11, 25, 12, 160), // 30D
  at(9, 20, 12, 140), // 90D
];

/// The card that has [title], to look for numbers inside one card only.
Finder cardOf(String title) => find.widgetWithText(AppCard, title);

/// [text] as a Stat shows it ("value unit"), inside the card titled [title].
Finder inCard(String title, String text) => find.descendant(
  of: cardOf(title),
  matching: find.text(text, findRichText: true),
);

const tir = 'Time in range', curve = 'Glucose curve';

class Harness {
  Harness(List<GlucoseReading> stored) : repo = FakeGlucoseRepository(stored);
  final FakeGlucoseRepository repo;
  final data = GlucoseTrendData();
  WeightData weights = WeightData();
  DateTime clock = today;

  Future<void> load() => data.load(repo, now: clock);

  Widget app() => MaterialApp(
    theme: buildTheme(Brightness.light),
    supportedLocales: L10n.supported,
    localizationsDelegates: GlobalMaterialLocalizations.delegates,
    home: AppScope<SensorSession>(
      notifier: SensorSession(),
      child: AppScope<MealLog>(
        notifier: MealLog(),
        child: AppScope<AlertInbox>(
          notifier: AlertInbox(_NoAlerts()),
          child: AppScope<GlucoseTrendData>(
            notifier: data,
            child: AppScope<WeightData>(
              notifier: weights,
              child: Scaffold(
                body: SummaryScreen(onNavigate: (_) {}, now: () => clock),
              ),
            ),
          ),
        ),
      ),
    ),
  );

  Future<void> pump(WidgetTester tester) async {
    // tall enough that every card of the list is built
    tester.view.physicalSize = const Size(1200, 9000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(app());
    await tester.pump();
  }
}

Future<void> tapRange(WidgetTester tester, String label) async {
  await tester.tap(find.text(label));
  await tester.pump(); // build: asks for older readings when needed
  await tester.pump(); // the load ends
}

void main() {
  group('period helpers', () {
    test('readingsOfDays keeps whole local days, oldest first', () {
      final r = readingsOfDays(
        [
          at(12, 9, 23, 1, 59),
          at(12, 7, 0, 2),
          at(12, 6, 23, 3, 59),
          at(12, 10, 0, 4),
        ],
        DateTime(2026, 12, 7),
        DateTime(2026, 12, 9),
      );
      expect(r.map((x) => x.value), [2, 1]);
    });

    test('dayCurve puts readings at their time of day', () {
      expect(dayCurve([at(12, 9, 9, 250, 30)]), [const Offset(9.5, 250)]);
    });

    test('eHbA1c needs readings on 14 different days', () {
      List<GlucoseReading> days(int n) => [
        for (var d = 0; d < n; d++)
          reading('$d', DateTime(2026, 11, 1 + d, 9), 154),
      ];
      expect(GlucoseStats.ofPeriod(days(13)).ehba1c, isNull);
      expect(GlucoseStats.ofPeriod(days(14)).ehba1c, closeTo(7.0, .01));
      // many readings, one day
      final oneDay = [
        for (var h = 0; h < 24; h++)
          reading('$h', DateTime(2026, 11, 1, h), 154),
      ];
      expect(GlucoseStats.ofPeriod(oneDay).ehba1c, isNull);
      expect(GlucoseStats.ofPeriod(oneDay).average, 154);
    });
  });

  group('GlucoseTrendData.ensureFrom', () {
    test(
      'loads an older period with history(before:), then covers it',
      () async {
        final repo = FakeGlucoseRepository([
          at(12, 8, 9, 120),
          at(8, 1, 9, 300),
        ]);
        final data = GlucoseTrendData();
        await data.load(repo, now: today);
        expect(data.covers(DateTime(2026, 9, 11)), isTrue);
        expect(data.covers(DateTime(2026, 9, 10)), isFalse);
        await data.ensureFrom(DateTime(2026, 6, 13));
        expect(data.covers(DateTime(2026, 6, 13)), isTrue);
        expect(repo.calls.last.before, DateTime(2026, 9, 11));
        expect(data.readings.map((r) => r.value), containsAll([120.0, 300.0]));
      },
    );

    test('a failed page leaves the period not covered and throws', () async {
      final repo = FakeGlucoseRepository([at(8, 1, 9, 300)]);
      final data = GlucoseTrendData();
      await data.load(repo, now: today);
      repo.fail = Exception('offline');
      await expectLater(
        data.ensureFrom(DateTime(2026, 6, 13)),
        throwsException,
      );
      expect(data.covers(DateTime(2026, 6, 13)), isFalse);
      repo.fail = null;
      await data.ensureFrom(DateTime(2026, 6, 13)); // the next one still runs
      expect(data.covers(DateTime(2026, 6, 13)), isTrue);
    });

    test('an older load of the previous account is dropped', () async {
      final a = FakeGlucoseRepository([at(8, 1, 9, 300)]);
      final b = FakeGlucoseRepository([at(12, 7, 9, 111)]);
      final data = GlucoseTrendData();
      await data.load(a, now: today);
      a.gate = Completer<void>();
      final older = data.ensureFrom(DateTime(2026, 6, 13));
      data.clear(); // sign-out
      await data.load(b, now: today); // another account
      a.gate!.complete();
      await older;
      expect(data.readings.map((r) => r.value), [111.0]);
      expect(data.covers(DateTime(2026, 6, 13)), isFalse);
    });
  });

  group('Summary screen', () {
    testWidgets(
      'each range: Time in range follows it, the curve stays on the day',
      (tester) async {
        final h = Harness(ranges);
        await h.load();
        await h.pump(tester);
        // 1D: today 100 and 250
        expect(inCard(tir, '175 mg/dL'), findsOneWidget);
        expect(inCard(curve, '2'), findsOneWidget);
        expect(inCard(curve, '100 mg/dL'), findsOneWidget);
        for (final (label, average) in [
          ('7D', '224'), // + 20, 600, 150
          ('14D', '208'), // + 130
          ('30D', '201'), // + 160
          ('90D', '194'), // + 140
        ]) {
          await tapRange(tester, label);
          expect(inCard(tir, '$average mg/dL'), findsOneWidget, reason: label);
          expect(inCard(curve, '2'), findsOneWidget, reason: label);
        }
        // 7D and more keep the extremes of 8 Dec
        expect(inCard(tir, '600 mg/dL'), findsOneWidget);
        expect(inCard(tir, '20 mg/dL'), findsOneWidget);
      },
    );

    testWidgets('a past date: both cards move to that day', (tester) async {
      final h = Harness(ranges);
      await h.load();
      await h.pump(tester);
      await tester.tap(find.byTooltip('Previous period'));
      await tester.pump();
      expect(find.text('Dec 8'), findsOneWidget);
      expect(inCard(tir, '310 mg/dL'), findsOneWidget); // (20 + 600) / 2
      expect(inCard(curve, '2'), findsOneWidget);
      expect(inCard(curve, '20 mg/dL'), findsOneWidget);
    });

    testWidgets(
      'a period older than 90 days: "--" until loaded, then its numbers',
      (tester) async {
        final h = Harness([...ranges, at(8, 1, 9, 300), at(8, 2, 9, 280)]);
        await h.load();
        await h.pump(tester);
        await tapRange(tester, '90D');
        expect(inCard(tir, '194 mg/dL'), findsOneWidget);

        h.repo.gate = Completer<void>();
        await tester.tap(find.byTooltip('Previous period')); // 13 Jun - 10 Sep
        await tester.pump();
        await tester.pump();
        // never the previous period's numbers, never a partial period
        expect(inCard(tir, '194 mg/dL'), findsNothing);
        expect(inCard(tir, '-- mg/dL'), findsNWidgets(3));
        expect(h.repo.calls.last.before, DateTime(2026, 9, 11));

        h.repo.gate!.complete();
        await tester.pump();
        await tester.pump();
        expect(inCard(tir, '290 mg/dL'), findsOneWidget); // (300 + 280) / 2
      },
    );

    testWidgets('a failed older load: the error snackbar and "--"', (
      tester,
    ) async {
      final h = Harness([...ranges, at(8, 1, 9, 300)]);
      await h.load();
      await h.pump(tester);
      await tapRange(tester, '90D');
      h.repo.fail = Exception('offline');
      await tester.tap(find.byTooltip('Previous period'));
      await tester.pump();
      await tester.pump();
      await tester.pump();
      expect(
        find.text('Something went wrong. Please try again.'),
        findsOneWidget,
      );
      expect(inCard(tir, '-- mg/dL'), findsNWidgets(3));
    });

    testWidgets('eHbA1c shows only with readings on 14 days', (tester) async {
      final h = Harness([
        for (var d = 0; d < 14; d++)
          reading('$d', DateTime(2026, 11, 26 + d, 9), 154), // 26 Nov - 9 Dec
      ]);
      await h.load();
      await h.pump(tester);
      await tapRange(tester, '7D');
      expect(inCard(tir, '-- %'), findsOneWidget); // 7 days of readings
      await tapRange(tester, '14D');
      expect(inCard(tir, '7.0 %'), findsOneWidget); // (154 + 46.7) / 28.7
    });

    testWidgets('midnight: "today" moves on; a picked date stays', (
      tester,
    ) async {
      final h = Harness([at(12, 9, 8, 100), at(12, 9, 9, 250, 30)]);
      h.clock = DateTime(2026, 12, 9, 23, 59, 30);
      await h.load();
      await h.pump(tester);
      expect(find.text('Today'), findsOneWidget);
      expect(inCard(curve, '2'), findsOneWidget);

      h.clock = DateTime(2026, 12, 10, 0, 0, 30);
      await tester.pump(const Duration(seconds: 31)); // the midnight timer
      expect(find.text('Today'), findsOneWidget);
      expect(inCard(curve, '0'), findsOneWidget); // 10 Dec: no readings yet
      expect(inCard(curve, '2'), findsNothing);

      // a date the patient picked does not move at the next midnight
      await tester.tap(find.byTooltip('Previous period'));
      await tester.pump();
      expect(find.text('Dec 9'), findsOneWidget);
      h.clock = DateTime(2026, 12, 11, 0, 0, 30);
      await tester.pump(const Duration(days: 1));
      expect(find.text('Dec 9'), findsOneWidget);
      expect(inCard(curve, '2'), findsOneWidget);
    });

    testWidgets('account switch: only the new account\'s readings', (
      tester,
    ) async {
      final h = Harness(ranges);
      await h.load();
      await h.pump(tester);
      expect(inCard(tir, '175 mg/dL'), findsOneWidget);

      h.data.clear();
      await tester.pump();
      expect(inCard(tir, '-- mg/dL'), findsNWidgets(3));
      expect(inCard(curve, '--'), findsOneWidget);

      await h.data.load(FakeGlucoseRepository([at(12, 9, 7, 90)]), now: today);
      await tester.pump();
      expect(inCard(tir, '90 mg/dL'), findsNWidgets(3));
      expect(inCard(curve, '1'), findsOneWidget);
      expect(inCard(tir, '175 mg/dL'), findsNothing);
    });
  });
}
