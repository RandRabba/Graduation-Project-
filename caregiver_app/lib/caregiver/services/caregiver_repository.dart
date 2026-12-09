import 'package:flutter/foundation.dart' show Listenable;

import '../models/models.dart';

/// The notification choices a caregiver can switch off: high, low, repeated
/// abnormal readings and reminder updates. Critical alerts (`crit`) are not
/// one of them: they are always on and never stored.
const List<String> kNotificationPrefKeys = <String>['high', 'low', 'rep', 'rem'];

/// Every choice on: what a caregiver starts with.
Map<String, bool> defaultNotificationPrefs() =>
    <String, bool>{for (final String k in kNotificationPrefKeys) k: true};

/// The choices stored in `users/{uid}.notificationPrefs`. Only the known keys
/// are read; a missing key, or a value that is not a bool, means on.
Map<String, bool> notificationPrefsFrom(Object? stored) {
  final Map<String, bool> prefs = defaultNotificationPrefs();
  if (stored is Map) {
    for (final String k in kNotificationPrefKeys) {
      final Object? v = stored[k];
      if (v is bool) prefs[k] = v;
    }
  }
  return prefs;
}

/// Data source for the Caregiver module.
///
/// Every method receives the caregiver's [AccessLevel] and must return only
/// what that level allows. The mock implementation filters locally so the UI
/// never holds restricted data, but in production this must be enforced by
/// the backend: the API should refuse to send restricted data at all.
abstract class CaregiverRepository {
  Patient get patient;

  CaregiverProfile get caregiver;

  /// The email address the patient added as a caregiver (demo data). With a
  /// live backend the "was this email added?" check is made by the backend
  /// when the caregiver registers, so this is empty there.
  String get invitedEmail;

  /// Fires when a live backend delivers new data. Null for the mock.
  Listenable? get changes;

  /// Loading, error and "no linked patient" states decided by a live backend.
  /// Null for the mock: the demo controls choose the state there.
  DataState? get liveState;

  /// Asks a live backend for fresh data (the "Try again" buttons).
  Future<void> reload();

  /// The caregiver leaves the patient: the link is removed.
  Future<void> disconnect();

  /// Saves the caregiver's own name and phone.
  Future<void> saveCaregiverProfile({required String name, required String phone});

  /// The caregiver's notification choices, by key of [kNotificationPrefKeys].
  /// A missing key means on. They are only stored: no notification reads them
  /// yet (the only notifications today are critical alerts and SOS).
  Map<String, bool> get notificationPrefs;

  /// Stores these choices (usually one key). Must not throw: a live backend
  /// puts the previous value back when the save fails.
  Future<void> saveNotificationPrefs(Map<String, bool> prefs);

  /// Latest reading, or null when the patient has none.
  GlucoseReading? latestReading({required bool stale});

  /// Reading history. Empty for [AccessLevel.basic].
  List<GlucoseReading> readingHistory(AccessLevel level);

  /// Latest HbA1c record. Null for [AccessLevel.basic].
  HbA1cRecord? hba1c(AccessLevel level);

  /// Basic sees critical alerts only. Extended sees all alerts.
  List<CaregiverAlert> alerts(AccessLevel level);

  /// Remembers that the caregiver has seen these alerts (by id). A live
  /// backend stores it, so the alerts stay read after a restart. Reading an
  /// alert never resolves it. Must not throw: a failure only means the alert
  /// is unread again next time.
  Future<void> markAlertsRead(List<String> ids);

  /// Related reading for an alert the caregiver is allowed to see.
  GlucoseReading? readingForAlert(CaregiverAlert alert);

  /// Chart series. Null for [AccessLevel.basic].
  ChartSeries? chart(AccessLevel level, ChartRange range);

  /// Summary numbers shown above the chart. Null for [AccessLevel.basic].
  RangeStats? rangeStats(AccessLevel level, ChartRange range);

  /// Health reports. Empty for [AccessLevel.basic].
  List<HealthReport> reports(AccessLevel level, ReportPeriod period);

  /// Chart for a single report. Null for [AccessLevel.basic].
  ChartSeries? reportChart(AccessLevel level, HealthReport report);

  /// Patient reminders. Empty for [AccessLevel.basic].
  List<Reminder> reminders(AccessLevel level);

  /// Doctor instructions the patient shared. Empty for [AccessLevel.basic].
  List<DoctorInstruction> instructions(AccessLevel level);
}
