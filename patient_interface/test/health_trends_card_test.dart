import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/app_state.dart';
import 'package:patient_interface/health_trends.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/models.dart';
import 'package:patient_interface/theme.dart';

import 'glucose_trend_test.dart' show FakeGlucoseRepository, dec8, now, reading;
import 'weight_fakes.dart';

/// The card alone, with [data] (and [weights]) in place of the app's notifiers. No Firebase.
Widget card(
  GlucoseTrendData data, {
  Locale locale = const Locale('en'),
  WeightData? weights,
}) => MaterialApp(
  theme: buildTheme(Brightness.light),
  locale: locale,
  supportedLocales: L10n.supported,
  localizationsDelegates: GlobalMaterialLocalizations.delegates,
  home: Scaffold(
    body: SingleChildScrollView(
      child: AppScope<GlucoseTrendData>(
        notifier: data,
        child: AppScope<WeightData>(
          notifier: weights ?? WeightData(),
          child: HealthTrendsCard(now: () => now),
        ),
      ),
    ),
  ),
);

Finder stat(String text) => find.text(text, findRichText: true);

/// The chart, by the number of points it announces.
Finder chartWith(int n) => find.byWidgetPredicate(
  (w) => w is Semantics && w.properties.label == 'Glucose chart with $n points',
);

Future<GlucoseTrendData> loaded(List<GlucoseReading> readings) async {
  final data = GlucoseTrendData();
  await data.load(FakeGlucoseRepository(readings), now: now);
  return data;
}

void main() {
  testWidgets('shows the stored readings: 8 Dec mean, Lowest 20, Highest 600', (
    tester,
  ) async {
    final data = await loaded([
      ...dec8,
      reading('d4', DateTime(2026, 12, 4, 9), 104),
    ]);
    await tester.pumpWidget(card(data));
    expect(find.text('Glucose trend'), findsOneWidget);
    // the mean of the 8 readings (185.4), not of the two daily means (150.5)
    expect(stat('185 mg/dL'), findsOneWidget);
    expect(stat('20 mg/dL'), findsOneWidget);
    expect(stat('600 mg/dL'), findsOneWidget);
    expect(find.byType(CustomPaint), findsWidgets);
    expect(chartWith(2), findsOneWidget);
  });

  testWidgets('a single reading is charted as one point', (tester) async {
    final data = await loaded([reading('a', DateTime(2026, 12, 5, 9), 133)]);
    await tester.pumpWidget(card(data));
    expect(chartWith(1), findsOneWidget);
    expect(stat('133 mg/dL'), findsNWidgets(3));
  });

  testWidgets('no readings: the empty state and no numbers', (tester) async {
    final data = await loaded(const []);
    await tester.pumpWidget(card(data));
    expect(find.text('No Glucose records in this period'), findsOneWidget);
    expect(stat('-- mg/dL'), findsNWidgets(3));
  });

  testWidgets('readings only before the period: the empty state', (
    tester,
  ) async {
    final data = await loaded([reading('old', DateTime(2026, 11, 20, 9), 140)]);
    await tester.pumpWidget(card(data));
    expect(find.text('No Glucose records in this period'), findsOneWidget);
    await tester.tap(find.text('30 days'));
    await tester.pump();
    expect(find.text('No Glucose records in this period'), findsNothing);
    expect(stat('140 mg/dL'), findsNWidgets(3));
  });

  testWidgets('other measurements are not stored: their empty state', (
    tester,
  ) async {
    final data = await loaded(dec8);
    final weights = WeightData();
    await weights.load(FakeWeightRepository(), now: now);
    await tester.pumpWidget(card(data, weights: weights));
    for (final m in [
      'carbs',
      'protein',
      'fat',
      'calories',
      'weight', // no weigh-ins stored
      'hba1c',
    ]) {
      await tester.ensureVisible(find.byKey(ValueKey('metric-$m')));
      await tester.tap(find.byKey(ValueKey('metric-$m')));
      await tester.pump();
      expect(
        find.textContaining('records in this period'),
        findsOneWidget,
        reason: m,
      );
    }
  });

  testWidgets('loading, then the readings', (tester) async {
    final repo = FakeGlucoseRepository(dec8)..gate = Completer<void>();
    final data = GlucoseTrendData();
    final loading = data.load(repo, now: now);
    await tester.pumpWidget(card(data));
    expect(find.text('Loading…'), findsOneWidget);
    expect(stat('-- mg/dL'), findsNWidgets(3));
    repo.gate!.complete();
    await loading;
    await tester.pump();
    expect(find.text('Loading…'), findsNothing);
    expect(stat('197 mg/dL'), findsOneWidget);
  });

  testWidgets('error with retry; a reading added meanwhile does not hide it', (
    tester,
  ) async {
    final repo = FakeGlucoseRepository(dec8)..fail = Exception('offline');
    final data = GlucoseTrendData();
    await data.load(repo, now: now);
    await tester.pumpWidget(card(data));
    expect(find.text('Could not load your glucose readings.'), findsOneWidget);

    data.addAll([reading('manual-1', DateTime(2026, 12, 8, 21), 250)]);
    await tester.pump();
    expect(find.text('Could not load your glucose readings.'), findsOneWidget);
    expect(stat('250 mg/dL'), findsNothing);
    expect(stat('-- mg/dL'), findsNWidgets(3));

    repo.fail = null;
    await tester.tap(find.text('Try again'));
    await tester.pump(); // the retry starts
    await tester.pump(); // and ends
    expect(find.text('Could not load your glucose readings.'), findsNothing);
    expect(stat('197 mg/dL'), findsOneWidget);
  });

  testWidgets('a reading saved after loading shows without reloading', (
    tester,
  ) async {
    final repo = FakeGlucoseRepository(dec8);
    final data = GlucoseTrendData();
    await data.load(repo, now: now);
    await tester.pumpWidget(card(data));
    final calls = repo.calls.length;
    data.addAll([reading('manual-1', DateTime(2026, 12, 9, 8), 15)]);
    await tester.pump();
    expect(stat('15 mg/dL'), findsOneWidget); // the new Lowest (below 20)
    expect(repo.calls, hasLength(calls));
  });

  testWidgets('Arabic error state', (tester) async {
    final repo = FakeGlucoseRepository(dec8)..fail = Exception('offline');
    final data = GlucoseTrendData();
    await data.load(repo, now: now);
    await tester.pumpWidget(card(data, locale: const Locale('ar')));
    expect(find.text('تعذّر تحميل قراءات السكر.'), findsOneWidget);
    expect(find.text('إعادة المحاولة'), findsOneWidget);
  });

  testWidgets('weight: the stored weigh-ins, not glucose', (tester) async {
    final data = await loaded(dec8);
    final weights = WeightData();
    await weights.load(
      FakeWeightRepository([
        weight('a', DateTime(2026, 12, 6, 7), 71.2),
        weight('b', DateTime(2026, 12, 8, 7), 70.4),
      ]),
      now: now,
    );
    await tester.pumpWidget(card(data, weights: weights));
    await tester.ensureVisible(find.byKey(const ValueKey('metric-weight')));
    await tester.tap(find.byKey(const ValueKey('metric-weight')));
    await tester.pump();
    expect(find.text('Weight trend'), findsOneWidget);
    expect(stat('70.4 kg'), findsOneWidget); // lowest
    expect(stat('71.2 kg'), findsOneWidget); // highest
    expect(stat('70.8 kg'), findsOneWidget); // average
    expect(
      find.byWidgetPredicate(
        (w) =>
            w is Semantics &&
            w.properties.label == 'Weight chart with 2 points',
      ),
      findsOneWidget,
    );
    // back to glucose: unchanged
    await tester.ensureVisible(find.byKey(const ValueKey('metric-glucose')));
    await tester.tap(find.byKey(const ValueKey('metric-glucose')));
    await tester.pump();
    expect(stat('20 mg/dL'), findsOneWidget);
  });

  testWidgets('weight: a failed load shows its own error and retry', (
    tester,
  ) async {
    final data = await loaded(dec8);
    final weights = WeightData();
    await weights.load(
      FakeWeightRepository()..failWith = Exception('offline'),
      now: now,
    );
    await tester.pumpWidget(card(data, weights: weights));
    await tester.ensureVisible(find.byKey(const ValueKey('metric-weight')));
    await tester.tap(find.byKey(const ValueKey('metric-weight')));
    await tester.pump();
    expect(find.text('Could not load your weight records.'), findsOneWidget);
    expect(find.text('Try again'), findsOneWidget);
  });

  group('weight: every weigh-in is its own point', () {
    // now = 9 Dec 2026; the 7-day period runs from 3 Dec 00:00 to the end of 9 Dec
    Future<WeightData> twoOnOneDay() async {
      final weights = WeightData();
      await weights.load(
        FakeWeightRepository([
          weight('w2', DateTime(2026, 12, 8, 13, 33), 70),
          weight('w1', DateTime(2026, 12, 8, 13, 27), 65),
        ]),
        now: now,
      );
      return weights;
    }

    Finder weightChart(int n) => find.byWidgetPredicate(
      (w) =>
          w is Semantics && w.properties.label == 'Weight chart with $n points',
    );

    Future<void> showWeight(WidgetTester tester, WeightData weights) async {
      await tester.pumpWidget(card(await loaded(dec8), weights: weights));
      await tester.ensureVisible(find.byKey(const ValueKey('metric-weight')));
      await tester.tap(find.byKey(const ValueKey('metric-weight')));
      await tester.pump();
    }

    /// Where the chart draws a weigh-in at [at] with [kg] (the painter's layout:
    /// 42 / 12 px side margins, 10 / 26 px top and bottom, a 64-72 kg axis for 65-70 kg).
    Offset pointAt(WidgetTester tester, DateTime at, double kg) {
      final r = tester.getRect(weightChart(2));
      final start = DateTime(2026, 12, 3), end = DateTime(2026, 12, 10);
      final f =
          at.difference(start).inMilliseconds /
          end.difference(start).inMilliseconds;
      final x = r.left + 42 + (r.width - 54) * f;
      final y = r.top + 10 + (r.height - 36) * (1 - (kg - 64) / 8);
      return Offset(x, y);
    }

    testWidgets('65 and 70 kg on one day: two points, numbers unchanged', (
      tester,
    ) async {
      await showWeight(tester, await twoOnOneDay());
      expect(weightChart(2), findsOneWidget);
      expect(stat('67.5 kg'), findsOneWidget); // average
      expect(stat('65.0 kg'), findsOneWidget); // lowest
      expect(stat('70.0 kg'), findsOneWidget); // highest
    });

    testWidgets('each weigh-in can be selected, with its date and time', (
      tester,
    ) async {
      await showWeight(tester, await twoOnOneDay());
      // same day, 6 minutes apart: told apart by height
      await tester.tapAt(pointAt(tester, DateTime(2026, 12, 8, 13, 33), 70));
      await tester.pump();
      expect(find.text('Tue, Dec 8 · 1:33 PM'), findsOneWidget);
      expect(stat('70.0 kg'), findsNWidgets(2)); // Selected and Highest

      await tester.tapAt(pointAt(tester, DateTime(2026, 12, 8, 13, 27), 65));
      await tester.pump();
      expect(find.text('Tue, Dec 8 · 1:27 PM'), findsOneWidget);
      expect(find.text('Tue, Dec 8 · 1:33 PM'), findsNothing);
      expect(stat('65.0 kg'), findsNWidgets(2)); // Selected and Lowest
    });

    testWidgets('glucose selection still shows the date only', (tester) async {
      await tester.pumpWidget(card(await loaded(dec8)));
      final r = tester.getRect(chartWith(1));
      await tester.tapAt(r.center);
      await tester.pump();
      final caption = tester.widget<Text>(
        find.byKey(const ValueKey('trend-selected')),
      );
      expect(caption.data, isNot(contains('PM')));
      expect(caption.data, isNot(contains('AM')));
    });
  });
}
