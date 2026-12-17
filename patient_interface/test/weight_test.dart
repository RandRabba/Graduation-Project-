// Weight records: BMI, validation, how they are stored in Firestore
// (patients/{uid}/weights), the repository and the WeightData the screens read.
import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/app_state.dart';
import 'package:patient_interface/firestore_weights.dart';
import 'package:patient_interface/health_trends.dart';
import 'package:patient_interface/mi_scale.dart';
import 'package:patient_interface/models.dart';
import 'package:patient_interface/weight.dart';

import 'weight_fakes.dart';

void main() {
  group('BMI', () {
    test('weight and height give kg/m², one decimal', () {
      expect(bmiOf(70, 175), 22.9); // 22.857
      expect(bmiOf(56.35, 165), 20.7); // 20.698
      expect(bmiOf(100, 200), 25.0);
    });

    test('no height, or a height out of range, gives no BMI', () {
      expect(bmiOf(70, null), isNull);
      expect(bmiOf(70, 0), isNull);
      expect(bmiOf(70, -170), isNull);
      expect(bmiOf(70, 49), isNull);
      expect(bmiOf(70, 251), isNull);
      expect(bmiOf(70, double.nan), isNull);
      expect(bmiOf(70, double.infinity), isNull);
    });

    test('no weight, or a weight out of range, gives no BMI', () {
      expect(bmiOf(null, 170), isNull);
      expect(bmiOf(0, 170), isNull);
      expect(bmiOf(301, 170), isNull);
    });

    test('a reading works out its own BMI from its own height', () {
      final r = weight('a', DateTime(2026), 80, heightCm: 180);
      expect(r.bmi, 24.7);
      expect(weight('b', DateTime(2026), 80).bmi, isNull);
    });
  });

  group('validation', () {
    WeightReading r({double kg = 70, double? h, String src = 'manual'}) =>
        WeightReading(
          id: '',
          kg: kg,
          heightCm: h,
          at: DateTime(2026),
          source: src,
        );

    test('valid: a weight in range, height missing or in range', () {
      expect(r().isValid, isTrue);
      expect(r(h: 170).isValid, isTrue);
      expect(r(src: kWeightSourceScale).isValid, isTrue);
    });

    test('invalid: weight out of range, bad height, unknown source', () {
      expect(r(kg: 1.9).isValid, isFalse);
      expect(r(kg: 300.1).isValid, isFalse);
      expect(r(kg: double.nan).isValid, isFalse);
      expect(r(h: 0).isValid, isFalse);
      expect(r(h: 260).isValid, isFalse);
      expect(r(src: 'dexcom').isValid, isFalse);
    });
  });

  test('display: kg with up to two decimals, change with its sign', () {
    expect(kgText(56.35), '56.35');
    expect(kgText(70.1), '70.1');
    expect(kgText(70), '70.0');
    expect(cmText(170), '170');
    expect(cmText(170.5), '170.5');
    expect(changeText(null), isNull);
    expect(changeText(0.4), '+0.4');
    expect(changeText(-1.25), '−1.25');
    expect(changeText(0.001), '0.0');
    final a = weight('a', DateTime(2026, 1, 2), 70.5);
    final b = weight('b', DateTime(2026, 1, 1), 71);
    expect(weightChange(a, b), -0.5);
    expect(weightChange(a, null), isNull);
  });

  group('stored fields', () {
    final at = DateTime.utc(2026, 12, 14, 8, 30, 5);

    test('a manual reading: only the fields it has', () {
      final r = weight('', at, 70.5, heightCm: 172);
      expect(weightDocId(r), 'manual-${at.millisecondsSinceEpoch ~/ 1000}');
      final d = weightToData(r);
      expect(d, {
        'kg': 70.5,
        'heightCm': 172.0,
        'at': Timestamp.fromDate(at),
        'source': 'manual',
      });
      final back = weightFromData('x', d)!;
      expect(back.kg, 70.5);
      expect(back.heightCm, 172);
      expect(back.at.toUtc(), at);
      expect(back.source, 'manual');
      expect(back.steady, isNull);
    });

    test('a scale reading keeps steady and the payload', () {
      final r = scaleReading(parseMiScale(kVerified).advert!, at: at);
      final d = weightToData(r);
      expect(d['source'], 'mi_scale_2');
      expect(d['steady'], true);
      expect(d['raw'], '22062cb2070101010f21');
      expect(d.containsKey('heightCm'), isFalse);
      expect(weightDocId(r), startsWith('mi_scale_2-'));
      final back = weightFromData('x', d)!;
      expect(back.fromScale, isTrue);
      expect(back.kg, 56.35);
      expect(back.raw, '22062cb2070101010f21');
    });

    test('broken documents are skipped; a bad height is dropped', () {
      final ts = Timestamp.fromDate(at);
      expect(weightFromData('x', {'at': ts}), isNull);
      expect(weightFromData('x', {'kg': 'heavy', 'at': ts}), isNull);
      expect(weightFromData('x', {'kg': 0, 'at': ts}), isNull);
      expect(weightFromData('x', {'kg': 70}), isNull);
      final noHeight = weightFromData('x', {
        'kg': 70,
        'heightCm': 0,
        'at': ts,
      })!;
      expect(noHeight.heightCm, isNull);
      expect(noHeight.bmi, isNull);
    });
  });

  group('FirestoreWeightRepository', () {
    late FakeDb db;
    late FirestoreWeightRepository repo;
    setUp(() {
      db = FakeDb();
      repo = FirestoreWeightRepository(firestore: db, uid: () => 'p1');
    });

    test('saves a manual reading under the patient, with createdAt', () async {
      final at = DateTime(2026, 12, 14, 8, 30);
      final saved = await repo.add(weight('', at, 70.5, heightCm: 172));
      final id = 'manual-${at.toUtc().millisecondsSinceEpoch ~/ 1000}';
      expect(saved!.id, id);
      final d = db.docs['patients/p1/weights/$id']!;
      expect(d['kg'], 70.5);
      expect(d['heightCm'], 172);
      expect(d['source'], 'manual');
      expect(d['createdAt'], FieldValue.serverTimestamp());
      expect(d.keys.toSet(), {'kg', 'heightCm', 'at', 'source', 'createdAt'});
    });

    test('saves a scale reading with its source', () async {
      final at = DateTime(2026, 12, 14, 9);
      final saved = await repo.add(
        scaleReading(parseMiScale(kVerified).advert!, at: at, heightCm: 165),
      );
      final d = db.docs['patients/p1/weights/${saved!.id}']!;
      expect(d['source'], 'mi_scale_2');
      expect(d['kg'], 56.35);
      expect(d['steady'], true);
      expect(d['raw'], '22062cb2070101010f21');
    });

    test('the same reading twice is stored once', () async {
      final r = weight('', DateTime(2026, 12, 14, 8), 70);
      expect(await repo.add(r), isNotNull);
      expect(await repo.add(r), isNull);
      expect(db.docs, hasLength(1));
    });

    test('an invalid reading is refused before writing', () async {
      await expectLater(
        repo.add(weight('', DateTime(2026), 500)),
        throwsA(isA<AppException>().having((e) => e.key, 'key', 'v_weight')),
      );
      expect(db.docs, isEmpty);
    });

    test('history: newest first, page by page; latest', () async {
      for (var d = 1; d <= 5; d++) {
        await repo.add(weight('', DateTime(2026, 12, d, 8), 70.0 + d));
      }
      final first = await repo.history(limit: 2);
      expect([for (final r in first.items) r.kg], [75, 74]);
      expect(first.nextBefore, DateTime(2026, 12, 4, 8));
      final second = await repo.history(limit: 2, before: first.nextBefore);
      expect([for (final r in second.items) r.kg], [73, 72]);
      final last = await repo.history(limit: 2, before: second.nextBefore);
      expect([for (final r in last.items) r.kg], [71]);
      expect(last.nextBefore, isNull);
      expect((await repo.latest())!.kg, 75);
    });

    test('only the signed-in patient\'s documents are used', () async {
      db.docs['patients/other/weights/manual-1'] = {
        'kg': 90,
        'at': Timestamp.fromDate(DateTime(2026, 12, 1)),
        'source': 'manual',
      };
      expect((await repo.history()).items, isEmpty);
      expect(await repo.latest(), isNull);
    });

    test('signed out: an error, nothing read', () async {
      final out = FirestoreWeightRepository(firestore: db, uid: () => null);
      await expectLater(out.history(), throwsA(isA<AppException>()));
    });
  });

  group('WeightData', () {
    final now = DateTime(2026, 12, 14, 10);

    test('latest, previous and the last height', () async {
      final data = WeightData();
      await data.load(
        FakeWeightRepository([
          weight('a', DateTime(2026, 12, 10), 71, heightCm: 172),
          weight('b', DateTime(2026, 12, 12), 70.5),
          weight('c', DateTime(2026, 12, 1), 72),
        ]),
        now: now,
      );
      expect(data.loaded, isTrue);
      expect(data.latest!.id, 'b');
      expect(data.previous!.id, 'a');
      expect(data.lastHeightCm, 172);
    });

    test('keeps the newest page even when it is older than 90 days', () async {
      final data = WeightData();
      await data.load(
        FakeWeightRepository([weight('old', DateTime(2025, 1, 1), 80)]),
        now: now,
      );
      expect(data.latest!.id, 'old');
    });

    test('a failed load keeps the error and can retry', () async {
      final repo = FakeWeightRepository([
        weight('a', DateTime(2026, 12, 1), 70),
      ])..failWith = const AppException('error_network');
      final data = WeightData();
      await data.load(repo, now: now);
      expect(data.loaded, isFalse);
      expect(data.error, isA<AppException>());
      repo.failWith = null;
      await data.retry();
      expect(data.loaded, isTrue);
      expect(data.latest!.id, 'a');
    });

    test('add and clear', () async {
      final data = WeightData();
      await data.load(FakeWeightRepository(), now: now);
      expect(data.latest, isNull);
      data.add(weight('n', now, 69));
      expect(data.latest!.kg, 69);
      data.clear();
      expect(data.latest, isNull);
      expect(data.loaded, isFalse);
    });
  });

  group('weightTrend', () {
    final now = DateTime(2026, 12, 14, 10);

    test('one point per weigh-in at its exact time, never a daily mean', () {
      final rs = [
        weight('a', DateTime(2026, 12, 14, 7), 70),
        weight('b', DateTime(2026, 12, 14, 21), 71),
        weight('c', DateTime(2026, 12, 10, 7), 72),
        weight('d', DateTime(2026, 10, 1), 75), // 90 days only
      ];
      final w7 = weightTrend(rs, now: now, days: 7);
      expect([for (final p in w7.points) p.value], [72, 70, 71]);
      expect(
        [for (final p in w7.points) p.day],
        [
          DateTime(2026, 12, 10, 7),
          DateTime(2026, 12, 14, 7),
          DateTime(2026, 12, 14, 21),
        ],
      );
      // the numbers are of the individual weigh-ins, as before
      expect(w7.lowest, 70);
      expect(w7.highest, 72);
      expect(w7.average, 71);
      final w90 = weightTrend(rs, now: now, days: 90);
      expect(w90.points, hasLength(4));
    });

    test(
      'two weigh-ins on one day (65 and 70 kg) are two points, in time order',
      () {
        final rs = [
          // given newest first, as the repository returns them
          weight('late', DateTime(2026, 12, 14, 13, 33), 70),
          weight('early', DateTime(2026, 12, 14, 13, 27), 65),
        ];
        final w = weightTrend(rs, now: now, days: 7);
        expect(w.points, hasLength(2));
        expect(w.points.first, (
          day: DateTime(2026, 12, 14, 13, 27),
          value: 65.0,
        ));
        expect(w.points.last, (
          day: DateTime(2026, 12, 14, 13, 33),
          value: 70.0,
        ));
        expect(w.average, 67.5);
        expect(w.lowest, 65);
        expect(w.highest, 70);
      },
    );

    test('glucose still averages a day (unchanged)', () {
      final g = glucoseTrend(
        [
          GlucoseReading(
            id: 'a',
            value: 100,
            at: DateTime(2026, 12, 14, 8),
            source: 'manual',
          ),
          GlucoseReading(
            id: 'b',
            value: 200,
            at: DateTime(2026, 12, 14, 20),
            source: 'manual',
          ),
        ],
        now: now,
        days: 7,
      );
      expect(g.points, hasLength(1));
      expect(g.points.single.value, 150);
      expect(g.points.single.day, DateTime(2026, 12, 14));
    });

    test('glucose keeps its weekly blocks at 90 days', () {
      final g = glucoseTrend(const [], now: now, days: 90);
      expect(g.points, isEmpty);
      expect(g.average, isNull);
    });
  });
}
