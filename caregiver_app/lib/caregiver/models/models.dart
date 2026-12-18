/// Domain models for the Caregiver module.
///
/// Everything here is plain Dart so it can be replaced by (or mapped from)
/// the real backend DTOs when the module is integrated.
library;

/// Text that exists in both supported languages.
class LocalizedText {
  const LocalizedText(this.en, this.ar);

  final String en;
  final String ar;

  String of(bool arabic) => arabic ? ar : en;
}

/// Monitoring level chosen by the patient. Never chosen by the caregiver.
///
/// The caregiver app currently shows ONE fixed set of read-only screens, so
/// the UI no longer branches on this. The type is kept so the repository can
/// still enforce a tier on the server side if the product brings tiers back.
enum AccessLevel { basic, extended }

/// Colour tone used for chips and status styling.
enum Tone { ok, ctl, high, low, crit }

/// Demonstration states for loading, empty, error and permission screens.
enum DataState {
  normal,
  loading,
  staleReading,
  noReading,
  noAlerts,
  error,
  revoked,
  noPatient,
}

enum PatientStatus { normal, controlled, critical }

enum GlucoseClass { ok, high, low, critHigh, critLow }

extension GlucoseClassX on GlucoseClass {
  Tone get tone {
    switch (this) {
      case GlucoseClass.ok:
        return Tone.ok;
      case GlucoseClass.high:
        return Tone.high;
      case GlucoseClass.low:
        return Tone.low;
      case GlucoseClass.critHigh:
      case GlucoseClass.critLow:
        return Tone.crit;
    }
  }

  /// Key into the string table, e.g. `c_critHigh`.
  String get key => 'c_$name';

  /// Non-colour cue so the class is readable without colour perception.
  String get glyph {
    switch (this) {
      case GlucoseClass.ok:
        return '✓ ';
      case GlucoseClass.high:
        return '↑ ';
      case GlucoseClass.low:
        return '↓ ';
      case GlucoseClass.critHigh:
      case GlucoseClass.critLow:
        return '! ';
    }
  }
}

enum ReadingType { fbs, rbs, ppbs }

extension ReadingTypeX on ReadingType {
  String get key => 'ty_${name.toUpperCase()}';
  String get code => name.toUpperCase();
}

enum ReadingSource { sensor, manual, simulator }

extension ReadingSourceX on ReadingSource {
  String get key => 'src_$name';
}

class GlucoseReading {
  const GlucoseReading({
    required this.id,
    required this.value,
    required this.type,
    required this.source,
    required this.time,
    required this.cls,
  });

  final String id;
  final int value;
  final ReadingType type;
  final ReadingSource source;
  final DateTime time;
  final GlucoseClass cls;
}

/// HbA1c is a percentage and is shown separately from glucose readings.
class HbA1cRecord {
  const HbA1cRecord({required this.percent, required this.time, required this.source});

  final double percent;
  final DateTime time;
  final ReadingSource source;
}

enum AlertKind { critHigh, critLow, low, high, repeated, sos }

enum AlertSeverity { critical, warning }

class CaregiverAlert {
  const CaregiverAlert({
    required this.id,
    required this.kind,
    required this.severity,
    required this.time,
    required this.relatedReadingId,
    this.value,
    this.note = '',
    this.read = false,
  });

  final String id;
  final AlertKind kind;
  final AlertSeverity severity;
  final DateTime time;
  final String relatedReadingId;

  /// Null for "repeated abnormal readings", which spans several readings.
  final int? value;

  /// What the patient typed when they sent an SOS. Empty for every other kind
  /// and when the patient wrote nothing.
  final String note;

  bool get hasNote => note.isNotEmpty;

  /// Raised by a reading of the sensor simulator: the patient app stores a
  /// reading, and so its alert, under an id that starts with the source.
  bool get simulated => relatedReadingId.startsWith('simulator-');

  /// The caregiver already opened it (or marked it as read), kept on the
  /// notification itself so it survives a restart. Read is not resolved.
  final bool read;

  bool get isCritical => severity == AlertSeverity.critical;

  bool get isLowSide => kind == AlertKind.low || kind == AlertKind.critLow;

  Tone get tone {
    switch (kind) {
      case AlertKind.critHigh:
      case AlertKind.critLow:
      case AlertKind.sos:
        return Tone.crit;
      case AlertKind.low:
        return Tone.low;
      case AlertKind.high:
      case AlertKind.repeated:
        return Tone.high;
    }
  }

  /// `a_<kind>` title key, `e_<kind>` short explanation, `dd_<kind>` detail.
  String get titleKey => 'a_$name';
  String get explKey => 'e_$name';
  String get detailKey => 'dd_$name';

  String get name => kind == AlertKind.repeated ? 'rep' : kind.name;
}

enum ChartRange { day, week, month }

/// Values to plot (mg/dL) with their x-axis labels.
class ChartSeries {
  const ChartSeries(this.values, this.labels);

  final List<int> values;
  final List<LocalizedText> labels;
}

class RangeStats {
  const RangeStats({
    required this.average,
    required this.inRangePercent,
    required this.lowPercent,
    required this.highPercent,
    required this.lowest,
    required this.highest,
    required this.count,
    required this.trend,
  });

  final int average;

  /// Time in range split, in percent. The three values add up to 100.
  final int inRangePercent;
  final int lowPercent;
  final int highPercent;

  /// Lowest and highest reading in the range, in mg/dL.
  final int lowest;
  final int highest;
  final int count;
  final LocalizedText trend;
}

enum ReportPeriod { daily, weekly, monthly }

class HealthReport {
  const HealthReport({
    required this.period,
    required this.index,
    required this.label,
    required this.average,
    required this.lowest,
    required this.highest,
    required this.count,
    required this.inRange,
    required this.high,
    required this.low,
    required this.critical,
    required this.abnormal,
    required this.criticalAlerts,
    required this.trend,
    this.start,
    this.end,
  });

  final ReportPeriod period;
  final int index;
  final LocalizedText label;
  final int average;
  final int lowest;
  final int highest;
  final int count;
  final int inRange;
  final int high;
  final int low;
  final int critical;
  final int abnormal;
  final int criticalAlerts;
  final LocalizedText trend;

  /// The time span the report covers: [start] is included, [end] is not.
  /// Null for the demo reports, which are written by hand.
  final DateTime? start;
  final DateTime? end;
}

/// What a reminder is for. The first three are the demo's; the patient app
/// has glucose, meal, appointment and general care.
enum ReminderType { medication, glucose, insulin, meal, appointment, general }

enum ReminderRepeat { once, daily, weekly }

/// [off] is a reminder the patient switched off.
enum ReminderStatus { done, upcoming, missed, off }

class Reminder {
  const Reminder({
    required this.name,
    required this.type,
    required this.time,
    required this.repeat,
    required this.status,
    this.dueOn,
  });

  final LocalizedText name;
  final ReminderType type;

  /// 24 hour `HH:mm`.
  final String time;
  final ReminderRepeat repeat;
  final ReminderStatus status;

  /// The day of a one-time reminder, or a day of the right weekday for a weekly
  /// one. Null for the demo's reminders and for daily ones.
  final DateTime? dueOn;
}

class DoctorInstruction {
  const DoctorInstruction({
    required this.title,
    required this.body,
    required this.sharedOn,
    required this.doctor,
  });

  final LocalizedText title;
  final LocalizedText body;
  final DateTime sharedOn;
  final LocalizedText doctor;
}

class EmergencyContact {
  const EmergencyContact({
    required this.name,
    required this.relation,
    required this.phone,
    required this.initials,
  });

  final LocalizedText name;
  final LocalizedText relation;
  final String phone;
  final LocalizedText initials;

  /// False when there is nobody to call: a live backend may not have a number.
  bool get hasPhone => phone.trim().isNotEmpty;
}

class Patient {
  const Patient({
    required this.name,
    required this.initials,
    required this.diabetesType,
    required this.doctorName,
    required this.clinic,
    required this.emergencyContact,
    required this.status,
  });

  final LocalizedText name;
  final LocalizedText initials;
  final LocalizedText diabetesType;
  final LocalizedText doctorName;
  final LocalizedText clinic;
  final EmergencyContact emergencyContact;
  final PatientStatus status;
}

class CaregiverProfile {
  const CaregiverProfile({
    required this.name,
    required this.initials,
    required this.email,
    required this.phone,
  });

  final LocalizedText name;
  final LocalizedText initials;
  final String email;
  final String phone;
}
