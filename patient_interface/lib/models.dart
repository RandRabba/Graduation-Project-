/// Records returned by the DMS backend. Server times are UTC; these hold local time.
library;

DateTime _time(Object? v) => DateTime.parse(v as String).toLocal();
DateTime? _timeOrNull(Object? v) => v == null ? null : _time(v);
double? _num(Object? v) => (v as num?)?.toDouble();

/// Server timestamp format for query cursors and request bodies.
String utcIso(DateTime t) => t.toUtc().toIso8601String();

class AppUser {
  const AppUser({
    required this.id,
    required this.role,
    required this.email,
    required this.fullName,
    this.dateOfBirth,
    this.diabetesType,
    this.phone,
    this.doctorId,
  });

  factory AppUser.fromJson(Map<String, dynamic> j) => AppUser(
    id: j['id'],
    role: j['role'],
    email: j['email'],
    fullName: j['full_name'],
    dateOfBirth: j['date_of_birth'] == null
        ? null
        : DateTime.parse(j['date_of_birth']),
    diabetesType: j['diabetes_type'],
    phone: j['phone'],
    doctorId: j['doctor_id'],
  );

  /// A profile stored in Firestore (`users/{uid}`). Empty text means "not set".
  factory AppUser.fromDoc(String uid, Map<String, dynamic> d) {
    String? text(Object? v) => v is String && v.trim().isNotEmpty ? v.trim() : null;
    return AppUser(
      id: uid,
      role: text(d['role']) ?? 'patient',
      email: text(d['email']) ?? '',
      fullName: text(d['fullName']) ?? '',
      dateOfBirth: DateTime.tryParse(text(d['dateOfBirth']) ?? ''),
      diabetesType: text(d['diabetesType']),
      phone: text(d['phone']),
      doctorId: text(d['doctorId']),
    );
  }

  final String id, role, email, fullName;
  final DateTime? dateOfBirth;
  final String? diabetesType, phone, doctorId;
}

/// Another account as others may see it (doctor or caregiver).
class Person {
  const Person({
    required this.id,
    required this.fullName,
    required this.email,
    this.specialty,
  });

  factory Person.fromJson(Map<String, dynamic> j) => Person(
    id: j['id'],
    fullName: j['full_name'],
    email: j['email'],
    specialty: j['specialty'],
  );

  final String id, fullName, email;
  final String? specialty;
}

class GlucoseReading {
  const GlucoseReading({
    required this.id,
    required this.value,
    required this.at,
    required this.source,
    this.sensor,
    this.note,
    this.timing,
  });

  factory GlucoseReading.fromJson(Map<String, dynamic> j) => GlucoseReading(
    id: j['id'],
    value: _num(j['value'])!,
    at: _time(j['timestamp']),
    source: j['source'] ?? 'manual',
    sensor: j['sensor'],
    note: j['note'],
    timing: j['timing'],
  );

  final String id, source;

  /// mg/dL
  final double value;
  final DateTime at;
  final String? sensor, note;

  /// When a manual reading was taken: one of `kReadingTypes` in manual_reading.dart
  /// (`fasting`, `before_meal`, `after_meal`, `random`). Null when not chosen.
  final String? timing;

  /// Whether the patient may delete this reading in the app: one they typed in themselves
  /// (`manual`) or a test reading of the sensor simulator (`simulator`, see `kSimulatorSource`
  /// in simulator_inbox.dart). Readings that came from a real sensor or meter stay.
  bool get canDelete => source == 'manual' || source == 'simulator';

  /// Whether deleting this reading also removes the alert it raised from the patient's
  /// notifications. Kept apart from [canDelete] on purpose: the alert of a real sensor or
  /// meter reading stays, even if deleting such a reading ever becomes possible.
  bool get alertGoesWithReading => source == 'manual' || source == 'simulator';
}

class AlertItem {
  const AlertItem({
    required this.id,
    required this.type,
    required this.message,
    required this.at,
    required this.read,
    this.glucose,
    this.readingAt,
    this.caregiverNotified,
    this.caregiverSeen,
  });

  factory AlertItem.fromJson(Map<String, dynamic> j) => AlertItem(
    id: j['id'],
    type: j['type'],
    message: j['message'] ?? '',
    at: _time(j['created_at']),
    read: j['read'] == true,
    glucose: _num(j['glucose']),
    readingAt: _timeOrNull(j['reading_at']),
    caregiverNotified: j['caregiver_notified'],
  );

  final String id, type, message;
  final DateTime at;
  final bool read;
  final double? glucose;
  final DateTime? readingAt;
  final bool? caregiverNotified;

  /// Whether the caregiver has opened the notification: true or false once
  /// it is known, null when the caregiver was not notified or it is not known.
  final bool? caregiverSeen;

  /// Raised by a reading of the sensor simulator: a glucose alert is stored
  /// under its reading's id, which starts with the reading's source.
  bool get simulated => id.startsWith('simulator-');

  AlertItem copyWith({bool? read, bool? caregiverSeen}) => AlertItem(
    id: id,
    type: type,
    message: message,
    at: at,
    read: read ?? this.read,
    glucose: glucose,
    readingAt: readingAt,
    caregiverNotified: caregiverNotified,
    caregiverSeen: caregiverSeen ?? this.caregiverSeen,
  );
}

enum ReminderRepeat { none, daily, weekly }

class Reminder {
  const Reminder({
    this.id,
    required this.title,
    this.description = '',
    this.category = 'general',
    required this.dueAt,
    this.repeat = ReminderRepeat.none,
    this.enabled = true,
    this.assignedBy,
    this.completed = false,
  });

  factory Reminder.fromJson(Map<String, dynamic> j) => Reminder(
    id: j['id'],
    title: j['title'],
    description: j['description'] ?? '',
    category: j['category'] ?? 'general',
    dueAt: _time(j['due_at']),
    repeat: ReminderRepeat.values.byName(j['repeat'] ?? 'none'),
    enabled: j['enabled'] != false,
    assignedBy: j['assigned_by_name'],
    completed: j['completed'] == true,
  );

  /// Null until saved.
  final String? id;
  final String title, description;

  /// glucose, meal, appointment or general
  final String category;
  final DateTime dueAt;
  final ReminderRepeat repeat;
  final bool enabled;

  /// Name of the doctor who assigned it; null for the patient's own reminders.
  final String? assignedBy;

  /// Marked done by the patient.
  final bool completed;

  bool get fromDoctor => assignedBy != null;

  Map<String, dynamic> toJson() => {
    'title': title,
    'description': description,
    'category': category,
    'due_at': utcIso(dueAt),
    'repeat': repeat.name,
    'enabled': enabled,
  };

  Reminder copyWith({String? id, bool? enabled, bool? completed}) => Reminder(
    id: id ?? this.id,
    title: title,
    description: description,
    category: category,
    dueAt: dueAt,
    repeat: repeat,
    enabled: enabled ?? this.enabled,
    assignedBy: assignedBy,
    completed: completed ?? this.completed,
  );

  /// When it next fires at or after [now], or null if a one-off is already past.
  /// Steps by calendar day so the wall-clock time survives daylight-saving changes.
  DateTime? nextAfter(DateTime now) {
    final d = dueAt;
    if (!d.isBefore(now)) return d;
    if (repeat == ReminderRepeat.none) return null;
    final step = repeat == ReminderRepeat.daily ? 1 : 7;
    final days = now.difference(d).inDays ~/ step * step;
    var n = days;
    DateTime at() => DateTime(d.year, d.month, d.day + n, d.hour, d.minute);
    while (at().isBefore(now)) {
      n += step;
    }
    return at();
  }
}

class Conversation {
  const Conversation({
    required this.id,
    required this.doctorId,
    required this.doctorName,
    required this.unread,
  });

  factory Conversation.fromJson(Map<String, dynamic> j) => Conversation(
    id: j['id'],
    doctorId: j['doctor_id'],
    doctorName: j['doctor_name'] ?? '',
    unread: j['unread'] == true,
  );

  final String id, doctorId, doctorName;
  final bool unread;
}

class ChatMessage {
  const ChatMessage({
    required this.id,
    required this.senderRole,
    required this.text,
    required this.at,
    required this.createdAt,
    this.pending = false,
  });

  factory ChatMessage.fromJson(Map<String, dynamic> j) => ChatMessage(
    id: j['id'],
    senderRole: j['sender_role'],
    text: j['text'],
    at: _time(j['created_at']),
    createdAt: j['created_at'],
  );

  final String id, senderRole, text;
  final DateTime at;

  /// The time as stored (UTC ISO text).
  final String createdAt;

  /// Still being saved: shown at once (the phone's own copy) until the server has stored it. Its
  /// [at] is the phone's time until then.
  final bool pending;

  bool get fromPatient => senderRole == 'patient';
}

/// One prescription the doctor sent. A changed dose is a new one, and the old one stays as history.
class Prescription {
  const Prescription({
    required this.id,
    required this.drug,
    required this.dose,
    required this.unit,
    required this.route,
    required this.frequency,
    required this.times,
    required this.start,
    required this.end,
    required this.status,
    this.startAt,
  });

  final String id, drug, unit, route, frequency;

  /// The doctor's status: active, replaced, stopped or completed.
  final String status;
  final double dose;

  /// The dose times, as "HH:MM".
  final List<String> times;

  /// The first day, and the day the course ends (not taken on it); null when it has no end.
  final DateTime start;
  final DateTime? end;

  /// The moment of the consultation that started it, when the doctor's dashboard sent it. The doses of the first
  /// day that were due before it are not taken yet (the treatment did not exist then).
  final DateTime? startAt;

  /// Taken now: active, and its course (if it has one) not over on [today].
  bool isCurrent(DateTime today) =>
      status == 'active' &&
      (end == null ||
          DateTime(today.year, today.month, today.day).isBefore(end!));

  /// [status], except that an active course that has ended is completed.
  String statusOn(DateTime today) =>
      status == 'active' && !isCurrent(today) ? 'completed' : status;
}

/// One dose the patient should take on one day: a time of a prescription version.
class DoseSlot {
  const DoseSlot({
    required this.versionId,
    required this.drug,
    required this.dose,
    required this.unit,
    required this.day,
    required this.time,
  });

  final String versionId, drug, unit;
  final double dose;

  /// The day as "YYYY-MM-DD" and the dose time as "HH:MM".
  final String day, time;

  /// Names the dose in the log: the id of its document in Firestore. One document per dose, so marking it twice is
  /// one record. The backend matches the prescription version, the day and the time (not this text).
  String get key => '${versionId}_${day}_$time';
}

/// The patient's caregiver invitation or active link.
class CaregiverLink {
  const CaregiverLink({
    required this.status,
    required this.shareGlucose,
    required this.caregiver,
  });

  factory CaregiverLink.fromJson(Map<String, dynamic> j) => CaregiverLink(
    status: j['status'],
    shareGlucose: j['share_glucose'] == true,
    caregiver: j['caregiver'] == null ? null : Person.fromJson(j['caregiver']),
  );

  /// pending, active or declined
  final String status;
  final bool shareGlucose;
  final Person? caregiver;
}
