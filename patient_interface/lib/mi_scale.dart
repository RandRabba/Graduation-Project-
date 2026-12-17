/// Reading the Xiaomi Mi Smart Scale 2 (XMTZC04HM) from its Bluetooth advertisements.
/// Pure Dart (no Flutter, no Bluetooth plugin), so every rule here is unit tested.
///
/// The scale needs no connection: while someone stands on it, it broadcasts the
/// weight in the service data of the Weight Scale service (0x181D), 10 bytes:
///
///     22 06 2C B2 07 01 01 01 0F 21
///     ^^ ^^^^^ ^^^^^^^^^^^^^^^^^^^^
///     |  |     bytes 3-9: not verified (they look like the scale's own clock:
///     |  |     B2 07 = 1970, then 01-01 01:15:33), never used as the time
///     |  bytes 1-2: the weight, little-endian, in 1/200 kg (0x2C06 = 11270 → 56.35 kg).
///     |  VERIFIED against the scale's display.
///     byte 0: flags, meaning NOT verified on this device, so not relied on
///
/// Because the flags are unverified, "steady" is decided only from what the app
/// observes (the same weight repeated over time), and a reading is never saved
/// without the patient confirming it.
/// Note: XMTZC05HM (body composition, service 0x181B) uses another format.
library;

import 'weight.dart';

/// Service data UUID (16-bit) of the Weight Scale service the scale advertises.
const kMiScaleServiceUuid = '181d';

/// The name the scale advertises.
const kMiScaleAdvName = 'MI SCALE2';

/// Length of the 181D service data of this scale.
const kMiScalePayloadLength = 10;

/// Most the scale can weigh (kg), from its specification.
const kMiScaleMaxKg = 150.0;

/// Why a payload was not accepted.
enum MiScaleParseError {
  /// Not 10 bytes.
  length,

  /// A value that is not a byte (outside 0-255).
  bytes,

  /// Above the scale's capacity, or so low that nobody is on it.
  range,
}

/// One decoded advertisement.
class MiScaleAdvert {
  MiScaleAdvert._(this.bytes);

  /// The 10 bytes as received.
  final List<int> bytes;

  /// Byte 0. Its meaning is not verified on this device.
  int get flags => bytes[0];

  /// Bytes 1-2, little-endian, in 1/200 kg.
  int get rawWeight => bytes[1] | (bytes[2] << 8);

  double get kg => rawWeight / 200;

  /// Bytes 3-9, as received (not verified; not used as the measurement time).
  List<int> get tail => bytes.sublist(3);

  /// Lower-case hex without spaces, as stored with a saved reading.
  String get hex =>
      bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
}

/// The result of [parseMiScale]: an advert, or why there is none.
class MiScaleParse {
  const MiScaleParse._(this.advert, this.error);
  final MiScaleAdvert? advert;
  final MiScaleParseError? error;
  bool get ok => advert != null;
}

/// Decodes the 181D service data of the scale.
///
/// A weight of 0 is valid (nobody on the scale); a weight above
/// [kMiScaleMaxKg] is refused, as is any payload that is not 10 bytes.
MiScaleParse parseMiScale(List<int> data) {
  if (data.length != kMiScalePayloadLength) {
    return const MiScaleParse._(null, MiScaleParseError.length);
  }
  if (data.any((b) => b < 0 || b > 255)) {
    return const MiScaleParse._(null, MiScaleParseError.bytes);
  }
  final advert = MiScaleAdvert._(List.unmodifiable(data));
  if (advert.kg > kMiScaleMaxKg) {
    return const MiScaleParse._(null, MiScaleParseError.range);
  }
  return MiScaleParse._(advert, null);
}

/// What the scale is showing, as the tracker sees it.
enum ScaleReadingState {
  /// Weight 0: nobody on the scale.
  empty,

  /// A weight that is still changing (or not seen for long enough yet).
  measuring,

  /// The same weight seen [MiScaleTracker.minRepeats] times over at least
  /// [MiScaleTracker.minHold]: ready for the patient to confirm.
  steady,

  /// The same weight as the reading just saved: a repeat of that measurement.
  alreadySaved,
}

class ScaleSample {
  const ScaleSample(this.state, this.advert);
  final ScaleReadingState state;
  final MiScaleAdvert advert;
  double get kg => advert.kg;
}

/// Turns the stream of advertisements into one steady reading per weigh-in.
///
/// The scale advertises many times a second, often the very same bytes: those
/// duplicates only count as "seen again". A weight is steady once the same value
/// has been seen [minRepeats] times over at least [minHold]; any other value
/// starts again. After [markSaved], adverts with the saved weight are reported as
/// [ScaleReadingState.alreadySaved] until the scale shows 0 or another weight, so
/// one weigh-in can never be offered (or saved) twice.
class MiScaleTracker {
  MiScaleTracker({
    this.minRepeats = 3,
    this.minHold = const Duration(milliseconds: 1500),
  });

  final int minRepeats;
  final Duration minHold;

  int? _value;
  DateTime? _since;
  int _count = 0;
  int? _saved;

  ScaleSample add(MiScaleAdvert a, DateTime at) {
    final v = a.rawWeight;
    if (v == 0) {
      _value = null;
      _since = null;
      _count = 0;
      _saved = null; // stepped off: the next weigh-in may have the same weight
      return ScaleSample(ScaleReadingState.empty, a);
    }
    if (v == _value) {
      _count++;
    } else {
      _value = v;
      _since = at;
      _count = 1;
      if (_saved != null && v != _saved) _saved = null;
    }
    if (v == _saved) return ScaleSample(ScaleReadingState.alreadySaved, a);
    // below what a person can weigh (an object on the scale): never offered
    final steady =
        _count >= minRepeats &&
        at.difference(_since!) >= minHold &&
        validWeightKg(a.kg);
    return ScaleSample(
      steady ? ScaleReadingState.steady : ScaleReadingState.measuring,
      a,
    );
  }

  /// The patient saved [a]: its weight is not offered again for this weigh-in.
  void markSaved(MiScaleAdvert a) {
    _saved = a.rawWeight;
    _count = 0;
    _since = null;
  }

  /// Forgets the weight being followed (a new scan). The saved weight stays locked.
  void restart() {
    _value = null;
    _since = null;
    _count = 0;
  }
}

/// A scale reading ready to save: [advert] seen steady, confirmed by the patient.
WeightReading scaleReading(
  MiScaleAdvert advert, {
  required DateTime at,
  double? heightCm,
}) => WeightReading(
  id: '',
  kg: advert.kg,
  at: at,
  source: kWeightSourceScale,
  heightCm: heightCm,
  steady: true,
  raw: advert.hex,
);
