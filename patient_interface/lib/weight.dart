/// Body weight records: the model, the limits that validate it, and the BMI.
/// Pure Dart (no Flutter, no Firebase), so it is easy to test.
library;

/// The bathroom scale the app reads over Bluetooth (model XMTZC04HM, weight only).
const kScaleName = 'Mi Smart Scale 2';

/// Where a weight came from, as stored in `source`.
const kWeightSourceScale = 'mi_scale_2';
const kWeightSourceManual = 'manual';
const kWeightSources = [kWeightSourceScale, kWeightSourceManual];

/// Accepted values. The same limits are checked by firestore.rules.
const kMinWeightKg = 2.0, kMaxWeightKg = 300.0;
const kMinHeightCm = 50.0, kMaxHeightCm = 250.0;

bool validWeightKg(num? kg) =>
    kg != null && kg.isFinite && kg >= kMinWeightKg && kg <= kMaxWeightKg;

bool validHeightCm(num? cm) =>
    cm != null && cm.isFinite && cm >= kMinHeightCm && cm <= kMaxHeightCm;

/// Body mass index (kg/m²) rounded to one decimal, or null when the weight or the
/// height is missing or out of range. The same rounding as the doctor dashboard.
double? bmiOf(num? kg, num? heightCm) {
  if (!validWeightKg(kg) || !validHeightCm(heightCm)) return null;
  final m = heightCm! / 100;
  return (kg! / (m * m) * 10).round() / 10;
}

/// One weigh-in: from the scale or typed in by the patient.
class WeightReading {
  const WeightReading({
    required this.id,
    required this.kg,
    required this.at,
    required this.source,
    this.heightCm,
    this.steady,
    this.raw,
  });

  /// Empty until saved.
  final String id;
  final double kg;

  /// The height the patient gave with this reading; null when not given.
  final double? heightCm;

  /// When it was measured (local time).
  final DateTime at;

  /// [kWeightSourceScale] or [kWeightSourceManual].
  final String source;

  /// Scale readings: whether the app saw the value hold steady before the patient
  /// confirmed it. Null for manual readings.
  final bool? steady;

  /// Scale readings: the advertisement payload as hex (e.g. `22062cb2...`), kept so
  /// the scale's still unverified flag bytes can be checked later. Null for manual readings.
  final String? raw;

  double? get bmi => bmiOf(kg, heightCm);

  bool get fromScale => source == kWeightSourceScale;

  /// Can be stored: a known source, a weight in range, and a height that is either
  /// missing or in range.
  bool get isValid =>
      kWeightSources.contains(source) &&
      validWeightKg(kg) &&
      (heightCm == null || validHeightCm(heightCm));

  WeightReading withId(String id) => WeightReading(
    id: id,
    kg: kg,
    at: at,
    source: source,
    heightCm: heightCm,
    steady: steady,
    raw: raw,
  );
}

/// A weight as shown: two decimals at most (the scale weighs in 0.05 kg steps), at
/// least one: 56.35, 70.1, 70.0.
String kgText(double kg) {
  final s = kg.toStringAsFixed(2);
  return s.endsWith('0') ? s.substring(0, s.length - 1) : s;
}

/// A height as shown: whole centimetres without decimals, otherwise one decimal.
String cmText(double cm) =>
    cm == cm.roundToDouble() ? '${cm.round()}' : cm.toStringAsFixed(1);

/// A change in kg with its sign (+0.4, −0.4, 0.0), or null without one.
String? changeText(double? kg) {
  if (kg == null) return null;
  final r = (kg * 100).round() / 100;
  if (r == 0) return '0.0';
  return '${r > 0 ? '+' : '−'}${kgText(r.abs())}';
}

/// The id a reading is stored under: one reading per source and second, so the same
/// weigh-in can never be stored twice (a retried save finds it already there).
String weightReadingId(WeightReading r) =>
    '${r.source}-${r.at.toUtc().millisecondsSinceEpoch ~/ 1000}';

/// The change from [previous] to [latest] in kg, or null without both.
double? weightChange(WeightReading? latest, WeightReading? previous) =>
    latest == null || previous == null ? null : latest.kg - previous.kg;
