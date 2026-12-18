import 'package:flutter/foundation.dart' show Listenable;

import '../models/models.dart';
import '../utils/formatters.dart' show MockClock;
import 'caregiver_repository.dart';
import 'firebase_caregiver_session.dart';
import 'glucose_math.dart';
import 'reminder_math.dart';

/// Real data for the Caregiver module, read through [FirebaseCaregiverSession].
///
/// What is connected: the caregiver's own profile, the linked patient's
/// profile, the loading / error / "no linked patient" states, and the
/// patient's glucose readings with the chart and summary built from them
/// (only while the patient shares glucose).
///
/// The alerts are the critical notifications (critical glucose and SOS) the
/// patient app writes for this caregiver.
///
/// The patient's reminders are read from `patients/{uid}/reminders`, and the
/// health reports (daily, weekly, monthly) are worked out from the same
/// readings as the chart, so both appear only while the patient shares glucose.
///
/// Not connected: HbA1c (no lab result is stored anywhere) and doctor
/// instructions (the Firestore rules let only the patient read them). They stay
/// empty here, so the screens show their empty states instead of invented
/// numbers.
class FirebaseCaregiverRepository implements CaregiverRepository {
  FirebaseCaregiverRepository(this._session) {
    // Real readings carry real dates: "today", "5 min ago" and month names must
    // use the real clock, not the fixed demo one.
    MockClock.live = true;
  }

  final FirebaseCaregiverSession _session;

  static const LocalizedText _blank = LocalizedText('', '');

  static const CaregiverProfile _noProfile = CaregiverProfile(
    name: _blank,
    initials: _blank,
    email: '',
    phone: '',
  );

  static const Patient _noPatient = Patient(
    name: _blank,
    initials: _blank,
    diabetesType: _blank,
    doctorName: _blank,
    clinic: _blank,
    emergencyContact: EmergencyContact(
      name: _blank,
      relation: _blank,
      phone: '',
      initials: _blank,
    ),
    status: PatientStatus.normal,
  );

  /// The patient's profile, with the status taken from the latest reading.
  @override
  Patient get patient {
    final Patient? p = _session.patient;
    if (p == null) return _noPatient;
    final PatientStatus status = statusFromLatest(
      _session.readings.isEmpty ? null : _session.readings.first,
    );
    if (status == p.status) return p;
    return Patient(
      name: p.name,
      initials: p.initials,
      diabetesType: p.diabetesType,
      doctorName: p.doctorName,
      clinic: p.clinic,
      emergencyContact: p.emergencyContact,
      status: status,
    );
  }

  @override
  CaregiverProfile get caregiver => _session.profile ?? _noProfile;

  /// The "was this email added?" check is made by Firestore when registering.
  @override
  String get invitedEmail => '';

  @override
  Listenable? get changes => _session;

  @override
  DataState? get liveState {
    switch (_session.phase) {
      case LinkPhase.loading:
        return DataState.loading;
      case LinkPhase.noPatient:
        return DataState.noPatient;
      case LinkPhase.error:
        return DataState.error;
      case LinkPhase.linked:
      case LinkPhase.signedOut:
        return DataState.normal;
    }
  }

  @override
  Future<void> reload() => _session.reload();

  @override
  Future<void> disconnect() => _session.disconnect();

  @override
  Future<void> saveCaregiverProfile({required String name, required String phone}) =>
      _session.saveProfile(name: name, phone: phone);

  /// Stored in the caregiver's own `users/{uid}` document.
  @override
  Map<String, bool> get notificationPrefs => _session.notificationPrefs;

  @override
  Future<void> saveNotificationPrefs(Map<String, bool> prefs) =>
      _session.saveNotificationPrefs(prefs);

  // ---- Readings ---------------------------------------------------------------

  @override
  GlucoseReading? latestReading({required bool stale}) =>
      _session.readings.isEmpty ? null : _session.readings.first;

  @override
  List<GlucoseReading> readingHistory(AccessLevel level) => _session.readings;

  @override
  ChartSeries? chart(AccessLevel level, ChartRange range) =>
      buildChart(_session.readings, range, DateTime.now());

  @override
  RangeStats? rangeStats(AccessLevel level, ChartRange range) =>
      buildStats(_session.readings, range, DateTime.now());

  @override
  GlucoseReading? readingForAlert(CaregiverAlert alert) {
    for (final GlucoseReading r in _session.readings) {
      if (r.id == alert.relatedReadingId) return r;
    }
    return null;
  }

  // ---- Alerts ---------------------------------------------------------------------

  @override
  List<CaregiverAlert> alerts(AccessLevel level) => _session.alerts;

  @override
  Future<void> markAlertsRead(List<String> ids) => _session.markAlertsRead(ids);

  // ---- Reports -----------------------------------------------------------------

  /// Built from the readings the caregiver already holds. When the list was
  /// cut at its limit, the days older than the oldest reading are left out.
  @override
  List<HealthReport> reports(AccessLevel level, ReportPeriod period) => buildReports(
        _session.readings,
        _session.alerts,
        period,
        DateTime.now(),
        loadedFrom: _session.readingsCapped && _session.readings.isNotEmpty
            ? _session.readings.last.time
            : null,
      );

  @override
  ChartSeries? reportChart(AccessLevel level, HealthReport report) =>
      buildReportChart(_session.readings, report);

  // ---- Reminders ---------------------------------------------------------------

  @override
  List<Reminder> reminders(AccessLevel level) =>
      buildReminders(_session.reminderInputs, DateTime.now());

  // ---- Not connected ---------------------------------------------------------

  /// No lab result is stored anywhere, so there is nothing to show (an
  /// estimate from a few finger-prick readings would mislead).
  @override
  HbA1cRecord? hba1c(AccessLevel level) => null;

  /// The Firestore rules let only the patient read the doctor's instructions.
  @override
  List<DoctorInstruction> instructions(AccessLevel level) => const <DoctorInstruction>[];
}
