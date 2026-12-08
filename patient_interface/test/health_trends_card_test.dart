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

/// The card alone, with [data] in place of the app's notifier. No Firebase.
Widget card(GlucoseTrendData data, {Locale locale = const Locale('en')}) =>
    MaterialApp(
      theme: buildTheme(Brightness.light),
      locale: locale,
      supportedLocales: L10n.supported,
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: Scaffold(
        body: SingleChildScrollView(
          child: AppScope<GlucoseTrendData>(
            notifier: data,
            child: HealthTrendsCard(now: () => now),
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
    await tester.pumpWidget(card(data));
    for (final m in [
      'carbs',
      'protein',
      'fat',
      'calories',
      'weight',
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
}
