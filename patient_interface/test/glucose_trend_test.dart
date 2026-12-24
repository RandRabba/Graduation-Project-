import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/app_state.dart';
import 'package:patient_interface/health_trends.dart';
import 'package:patient_interface/models.dart';
import 'package:patient_interface/repositories.dart';

GlucoseReading reading(String id, DateTime at, double value) =>
    GlucoseReading(id: id, value: value, at: at, source: 'manual');

/// 9 Dec 2026 at 00:00, local time: the moment of the screenshots.
final now = DateTime(2026, 12, 9);

/// The 7 readings of 8 Dec from the report: mean 197, lowest 20, highest 600.
final dec8 = [
  for (final (i, v) in <double>[20, 600, 150, 180, 200, 170, 59].indexed)
    reading('d8-$i', DateTime(2026, 12, 8, 8 + i), v),
];

class _Page implements Paged<GlucoseReading> {
  _Page(this.items, this.nextBefore);
  @override
  final List<GlucoseReading> items;
  @override
  final DateTime? nextBefore;
}

/// Pages through [stored] newest first, like the Firestore repository. A [gate] holds
/// every page until it completes; [fail] makes every call throw.
class FakeGlucoseRepository implements GlucoseRepository {
  FakeGlucoseRepository(List<GlucoseReading> stored)
    : stored = [...stored]..sort((a, b) => b.at.compareTo(a.at));

  final List<GlucoseReading> stored;
  final calls = <({int limit, DateTime? before})>[];
  Completer<void>? gate;
  Object? fail;

  @override
  Future<Paged<GlucoseReading>> history({
    int limit = 50,
    DateTime? before,
  }) async {
    calls.add((limit: limit, before: before));
    if (gate != null) await gate!.future;
    if (fail != null) throw fail!;
    final older = [
      for (final r in stored)
        if (before == null || r.at.isBefore(before)) r,
    ];
    final items = older.take(limit).toList();
    final more = items.isNotEmpty && items.length == limit;
    return _Page(items, more ? items.last.at : null);
  }

  @override
  Future<GlucoseAddResult> add(List<GlucoseReading> readings) =>
      throw UnimplementedError();

  /// The ids [delete] removed, in order.
  final deleted = <String>[];

  @override
  Future<void> delete(GlucoseReading reading) async {
    if (fail != null) throw fail!;
    deleted.add(reading.id);
    stored.removeWhere((r) => r.id == reading.id);
  }
}

/// The first local day of 2026 that is 23 hours long (clocks go forward), or null
/// when this computer's time zone has no daylight saving.
DateTime? springForwardDay() {
  for (var d = DateTime(2026, 1, 1); d.year == 2026;) {
    final next = DateTime(d.year, d.month, d.day + 1);
    if (next.difference(d).inHours == 23) return d;
    d = next;
  }
  return null;
}

void main() {
  group('glucoseTrend', () {
    test('windows are 7, 30 and 90 local days including today', () {
      expect(
        glucoseTrend(const [], now: now, days: 7).from,
        DateTime(2026, 12, 3),
      );
      expect(
        glucoseTrend(const [], now: now, days: 30).from,
        DateTime(2026, 11, 10),
      );
      expect(
        glucoseTrend(const [], now: now, days: 90).from,
        DateTime(2026, 9, 11),
      );
      expect(
        glucoseTrend(const [], now: now, days: 7).to,
        DateTime(2026, 12, 9),
      );
    });

    test('keeps readings from the first day 00:00 to today 23:59 only', () {
      final t = glucoseTrend(
        [
          reading('before', DateTime(2026, 12, 2, 23, 59), 300),
          reading('first', DateTime(2026, 12, 3), 100),
          reading('today', DateTime(2026, 12, 9, 23, 59), 140),
          reading('future', DateTime(2026, 12, 10), 400),
        ],
        now: now,
        days: 7,
      );
      expect(t.points, [
        (day: DateTime(2026, 12, 3), value: 100.0),
        (day: DateTime(2026, 12, 9), value: 140.0),
      ]);
      expect(t.lowest, 100);
      expect(t.highest, 140);
    });

    test('"today" comes from now, not from the first call', () {
      final r = [reading('a', DateTime(2026, 12, 9, 10), 120)];
      expect(glucoseTrend(r, now: now, days: 7).points, hasLength(1));
      final later = DateTime(2026, 12, 20);
      expect(glucoseTrend(r, now: later, days: 7).points, isEmpty);
    });

    test('no readings: no points and no numbers', () {
      final t = glucoseTrend(const [], now: now, days: 30);
      expect(t.points, isEmpty);
      expect(t.average, isNull);
      expect(t.lowest, isNull);
      expect(t.highest, isNull);
    });

    test('one reading: one point on its own day', () {
      final t = glucoseTrend(
        [reading('a', DateTime(2026, 12, 5, 7, 30), 133)],
        now: now,
        days: 7,
      );
      expect(t.points, [(day: DateTime(2026, 12, 5), value: 133.0)]);
      expect((t.average, t.lowest, t.highest), (133.0, 133.0, 133.0));
    });

    test(
      'a day is the mean of its readings; the numbers keep the extremes',
      () {
        final t = glucoseTrend(dec8, now: now, days: 7);
        expect(t.points, [(day: DateTime(2026, 12, 8), value: 197.0)]);
        expect(t.average, 197);
        expect(t.lowest, 20);
        expect(t.highest, 600);
      },
    );

    test('average comes from the readings, not from the daily means', () {
      final t = glucoseTrend(
        [
          ...dec8, // 7 readings, mean 197
          reading('d4', DateTime(2026, 12, 4, 9), 97),
        ],
        now: now,
        days: 7,
      );
      expect(t.points.map((p) => p.value), [97.0, 197.0]);
      expect(t.average, (197 * 7 + 97) / 8); // 184.5, not (97 + 197) / 2 = 147
    });

    test('days without readings get no point and no zero', () {
      final t = glucoseTrend(
        [
          reading('a', DateTime(2026, 11, 12, 9), 110),
          reading('b', DateTime(2026, 12, 1, 9), 150),
        ],
        now: now,
        days: 30,
      );
      expect(t.points.map((p) => p.day), [
        DateTime(2026, 11, 12),
        DateTime(2026, 12, 1),
      ]);
      expect(t.points.every((p) => p.value > 0), isTrue);
    });

    test('newest-first input gives oldest-first points', () {
      final t = glucoseTrend(
        [
          reading('c', DateTime(2026, 12, 8, 9), 180),
          reading('b', DateTime(2026, 12, 6, 9), 160),
          reading('a', DateTime(2026, 12, 4, 9), 140),
        ],
        now: now,
        days: 7,
      );
      expect(t.points.map((p) => p.day), [
        DateTime(2026, 12, 4),
        DateTime(2026, 12, 6),
        DateTime(2026, 12, 8),
      ]);
    });

    test('3 months: 7-day blocks from the first day, placed on that day', () {
      final from = DateTime(2026, 9, 11);
      DateTime day(int k) => DateTime(from.year, from.month, from.day + k, 12);
      final t = glucoseTrend(
        [
          reading('0', day(0), 100), // block 0
          reading('6', day(6), 200), // block 0 (its last day)
          reading('7', day(7), 300), // block 1 (its first day)
          reading('89', day(89), 50), // the last block: days 84-89, today
          reading(
            '15',
            day(15),
            75,
          ), // block 2, newest-first order does not matter
        ],
        now: now,
        days: 90,
      );
      expect(t.points, [
        (day: DateTime(2026, 9, 11), value: 150.0),
        (day: DateTime(2026, 9, 18), value: 300.0),
        (day: DateTime(2026, 9, 25), value: 75.0),
        (day: DateTime(2026, 12, 4), value: 50.0),
      ]);
      expect(t.lowest, 50);
      expect(t.highest, 300);
      expect(t.average, (100 + 200 + 300 + 50 + 75) / 5);
    });

    test('3 months keeps Lowest 20 and Highest 600 inside a weekly mean', () {
      final t = glucoseTrend(dec8, now: now, days: 90);
      expect(t.points, hasLength(1));
      expect(t.points.single.value, 197);
      expect((t.lowest, t.highest), (20.0, 600.0));
    });

    test('weekly blocks stay 7 calendar days across a daylight saving change', () {
      final dst = springForwardDay();
      if (dst == null) {
        markTestSkipped('this computer\'s time zone has no daylight saving');
        return;
      }
      // the window's day 30 is the 23-hour day
      final from = DateTime(dst.year, dst.month, dst.day - 30);
      final today = DateTime(from.year, from.month, from.day + 89);
      // the old grouping (Duration.inDays) counts one day less after the change
      final dayAfter = DateTime(dst.year, dst.month, dst.day + 1);
      expect(dayAfter.difference(from).inDays, 30);
      // one reading at noon on each of the 90 days, valued by its day number
      final readings = [
        for (var k = 0; k < 90; k++)
          reading(
            '$k',
            DateTime(from.year, from.month, from.day + k, 12),
            k * 1.0,
          ),
      ];
      final t = glucoseTrend(readings.reversed, now: today, days: 90);
      expect(t.from, from);
      expect(t.points, hasLength(13));
      for (var b = 0; b < 12; b++) {
        // days 7b..7b+6: mean 7b+3; a day put in the wrong block would move it
        expect(t.points[b].value, 7.0 * b + 3, reason: 'block $b');
        expect(
          t.points[b].day,
          DateTime(from.year, from.month, from.day + 7 * b),
        );
      }
      expect(t.points.last.value, (84 + 89) / 2); // days 84-89
    });
  });

  group('GlucoseTrendData', () {
    test('loads every page needed for 90 days and stops there', () async {
      // 4 readings a day for 120 days: 480 stored, 360 of them in the window
      final stored = [
        for (var k = 0; k < 120; k++)
          for (var h = 0; h < 4; h++)
            reading('$k-$h', DateTime(2026, 12, 9 - k, 6 + 4 * h), 100.0 + h),
      ];
      final repo = FakeGlucoseRepository(stored);
      final data = GlucoseTrendData();
      await data.load(repo, now: now);
      expect(data.loaded, isTrue);
      expect(data.error, isNull);
      expect(data.readings, hasLength(360));
      expect(
        repo.calls,
        hasLength(2),
      ); // 200 + 200: the second page reaches past the window
      expect(repo.calls.every((c) => c.limit == 200), isTrue);
    });

    test('a reading added while loading is kept once (merged by id)', () async {
      final saved = reading('manual-1', DateTime(2026, 12, 8, 21), 250);
      final repo = FakeGlucoseRepository([...dec8, saved])
        ..gate = Completer<void>();
      final data = GlucoseTrendData();
      final loading = data.load(repo, now: now);
      expect(data.loading, isTrue);
      data.addAll([saved]); // the patient saves while the 90 days load
      final other = reading('manual-2', DateTime(2026, 12, 8, 22), 90);
      data.addAll([other]); // saved after the query read its page
      repo.gate!.complete();
      await loading;
      final ids = data.readings.map((r) => r.id).toList();
      expect(ids.where((id) => id == 'manual-1'), hasLength(1));
      expect(ids, contains('manual-2'));
      expect(ids, hasLength(dec8.length + 2));
    });

    test('after a failed load, adding a reading keeps the error', () async {
      final repo = FakeGlucoseRepository(dec8)..fail = Exception('offline');
      final data = GlucoseTrendData();
      await data.load(repo, now: now);
      expect(data.loaded, isFalse);
      expect(data.error, isNotNull);
      data.addAll([reading('manual-1', DateTime(2026, 12, 8, 21), 250)]);
      expect(data.loaded, isFalse);
      expect(data.error, isNotNull);
      repo.fail = null;
      await data.retry();
      expect(data.loaded, isTrue);
      expect(data.error, isNull);
      expect(data.readings, hasLength(dec8.length)); // what Firestore has
    });

    test('clear forgets the readings and drops a load still running', () async {
      final repo = FakeGlucoseRepository(dec8)..gate = Completer<void>();
      final data = GlucoseTrendData();
      final loading = data.load(repo, now: now);
      data.clear();
      repo.gate!.complete();
      await loading;
      expect(data.readings, isEmpty);
      expect(data.loaded, isFalse);
      expect(data.loading, isFalse);
    });

    test(
      'a slow load of the previous account does not land in the next one',
      () async {
        final first = FakeGlucoseRepository(dec8)..gate = Completer<void>();
        final second = FakeGlucoseRepository([
          reading('b-1', DateTime(2026, 12, 7, 9), 111),
        ]);
        final data = GlucoseTrendData();
        final slow = data.load(first, now: now);
        await data.load(second, now: now);
        first.gate!.complete();
        await slow;
        expect(data.readings.map((r) => r.id), ['b-1']);
        expect(data.loaded, isTrue);
      },
    );
  });
}
