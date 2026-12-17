// The Mi Smart Scale 2 (XMTZC04HM) advertisement parser and the steady-reading rule.
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/mi_scale.dart';
import 'package:patient_interface/weight.dart';

import 'weight_fakes.dart';

void main() {
  final t0 = DateTime(2026, 12, 14, 8);
  DateTime ms(int n) => t0.add(Duration(milliseconds: n));

  group('parseMiScale', () {
    test('the verified payload 22 06 2C B2 07 01 01 01 0F 21 is 56.35 kg', () {
      final p = parseMiScale(kVerified);
      expect(p.ok, isTrue);
      expect(p.advert!.rawWeight, 0x2C06);
      expect(p.advert!.rawWeight, 11270);
      expect(p.advert!.kg, 56.35);
      expect(p.advert!.hex, '22062cb2070101010f21');
      expect(p.advert!.flags, 0x22);
    });

    test(
      'the weight is little-endian: bytes 1-2 swapped give another value',
      () {
        // big-endian would read 0x062C = 1580 → 7.9 kg
        final swapped = [...kVerified]
          ..[1] = 0x2C
          ..[2] = 0x06;
        expect(parseMiScale(swapped).advert!.kg, 7.9);
        expect(parseMiScale(payloadFor(0x0100)).advert!.rawWeight, 256);
        expect(parseMiScale(payloadFor(0x0001)).advert!.rawWeight, 1);
      },
    );

    test('the first byte (flags) is never part of the weight', () {
      for (final flags in [0x00, 0x02, 0x22, 0xA2, 0xFF]) {
        expect(parseMiScale(payloadFor(11270, flags: flags)).advert!.kg, 56.35);
      }
    });

    test('a payload that is not 10 bytes is refused', () {
      for (final n in [0, 1, 3, 9, 11, 13]) {
        final p = parseMiScale(List.filled(n, 1));
        expect(p.ok, isFalse, reason: '$n bytes');
        expect(p.error, MiScaleParseError.length);
      }
    });

    test('values that are not bytes are refused', () {
      expect(
        parseMiScale([...kVerified]..[4] = 256).error,
        MiScaleParseError.bytes,
      );
      expect(
        parseMiScale([...kVerified]..[0] = -1).error,
        MiScaleParseError.bytes,
      );
    });

    test('a weight above the scale capacity (150 kg) is refused', () {
      expect(parseMiScale(payloadFor(30000)).advert!.kg, 150); // the limit
      expect(parseMiScale(payloadFor(30001)).error, MiScaleParseError.range);
      expect(parseMiScale(payloadFor(0xFFFF)).error, MiScaleParseError.range);
    });

    test('weight 0 (nobody on the scale) is decoded, not an error', () {
      final p = parseMiScale(payloadFor(0));
      expect(p.ok, isTrue);
      expect(p.advert!.kg, 0);
    });

    test(
      'the example weight is never invented: other bytes give other weights',
      () {
        expect(parseMiScale(payloadFor(14000)).advert!.kg, 70);
      },
    );
  });

  group('MiScaleTracker (steady readings)', () {
    MiScaleAdvert a(int raw) => parseMiScale(payloadFor(raw)).advert!;

    test('steady only after 3 identical values over at least 1.5 s', () {
      final t = MiScaleTracker();
      expect(t.add(a(11270), ms(0)).state, ScaleReadingState.measuring);
      expect(t.add(a(11270), ms(500)).state, ScaleReadingState.measuring);
      // 3 adverts, but only 1.0 s
      expect(t.add(a(11270), ms(1000)).state, ScaleReadingState.measuring);
      expect(t.add(a(11270), ms(1500)).state, ScaleReadingState.steady);
    });

    test('a burst of duplicate adverts at once is not enough', () {
      final t = MiScaleTracker();
      for (var i = 0; i < 20; i++) {
        expect(t.add(a(11270), ms(i)).state, ScaleReadingState.measuring);
      }
    });

    test('a changing weight starts again', () {
      final t = MiScaleTracker();
      t.add(a(11200), ms(0));
      t.add(a(11200), ms(800));
      t.add(a(11270), ms(1600)); // changed
      expect(t.add(a(11270), ms(2400)).state, ScaleReadingState.measuring);
      expect(t.add(a(11270), ms(3100)).state, ScaleReadingState.steady);
    });

    test('weight 0 is "empty" and is never steady', () {
      final t = MiScaleTracker();
      for (var i = 0; i < 10; i++) {
        expect(t.add(a(0), ms(i * 500)).state, ScaleReadingState.empty);
      }
    });

    test('a weight below what a person weighs is never offered', () {
      final t = MiScaleTracker();
      for (var i = 0; i < 10; i++) {
        expect(t.add(a(100), ms(i * 500)).state, ScaleReadingState.measuring);
      }
    });

    test('after saving, repeats of that weigh-in are "alreadySaved"', () {
      final t = MiScaleTracker();
      for (var i = 0; i < 4; i++) {
        t.add(a(11270), ms(i * 500));
      }
      t.markSaved(a(11270));
      for (var i = 4; i < 20; i++) {
        expect(
          t.add(a(11270), ms(i * 500)).state,
          ScaleReadingState.alreadySaved,
        );
      }
    });

    test(
      'the lock stays across a new scan, and ends when the scale shows 0',
      () {
        final t = MiScaleTracker()..markSaved(a(11270));
        t.restart();
        expect(t.add(a(11270), ms(0)).state, ScaleReadingState.alreadySaved);
        t.add(a(0), ms(500)); // stepped off
        t.add(a(11270), ms(1000));
        t.add(a(11270), ms(1500));
        expect(t.add(a(11270), ms(2500)).state, ScaleReadingState.steady);
      },
    );

    test('the lock ends when another weight is shown', () {
      final t = MiScaleTracker()..markSaved(a(11270));
      t.add(a(11300), ms(0));
      t.add(a(11270), ms(100));
      t.add(a(11270), ms(1000));
      expect(t.add(a(11270), ms(1700)).state, ScaleReadingState.steady);
    });
  });

  test('scaleReading keeps the source, the payload and the height', () {
    final r = scaleReading(
      parseMiScale(kVerified).advert!,
      at: t0,
      heightCm: 170,
    );
    expect(r.source, kWeightSourceScale);
    expect(r.kg, 56.35);
    expect(r.heightCm, 170);
    expect(r.steady, isTrue);
    expect(r.raw, '22062cb2070101010f21');
    expect(r.at, t0);
    expect(r.isValid, isTrue);
  });
}
