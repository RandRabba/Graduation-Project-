/// Contracts for the reminders, glucose record, weight record, alert history and doctor chat features.
/// The app uses the example instances in demo_data.dart until real ones exist.
library;

import 'package:flutter/widgets.dart';
import 'doctor_connection.dart' show DoctorConnectionApi;
import 'health_reports.dart' show HealthReportsApi;
import 'models.dart';
import 'weight.dart';

/// One page of a newest-first list. Pass [nextBefore] back to load older items.
abstract class Paged<T> {
  List<T> get items;

  /// Null when there are no older items.
  DateTime? get nextBefore;
}

/// The patient's reminders.
abstract class ReminderRepository {
  /// Every reminder, soonest due first.
  Future<List<Reminder>> list();

  /// Creates [r] when it has no id, otherwise replaces it. Returns the saved copy.
  Future<Reminder> save(Reminder r);

  Future<Reminder> setEnabled(String id, bool enabled);

  Future<void> delete(String id);
}

/// Result of adding readings; re-sending a reading already stored counts as a duplicate.
abstract class GlucoseAddResult {
  List<GlucoseReading> get created;
  int get duplicates;

  /// Alerts raised by the new readings.
  List<AlertItem> get alerts;
}

/// The patient's stored glucose readings.
abstract class GlucoseRepository {
  /// Newest first, readings taken before [before] when given.
  Future<Paged<GlucoseReading>> history({int limit = 50, DateTime? before});

  Future<GlucoseAddResult> add(List<GlucoseReading> readings);

  /// Removes one stored reading (an entry made by mistake). The alerts and notifications it
  /// already raised stay in the history; deleting never raises or clears an alert.
  Future<void> delete(String id);
}

/// The signed-in user's alert history.
abstract class AlertRepository {
  /// Newest first, alerts created before [before] when given.
  Future<Paged<AlertItem>> history({int limit = 50, DateTime? before});

  Future<int> unreadCount();

  Future<void> markRead(String id);

  Future<void> markAllRead();
}

/// Paid features the patient can unlock.
enum PaidFeature { doctorChat }

/// Whether the patient has paid for a feature.
abstract class EntitlementRepository {
  Future<bool> hasAccess(PaidFeature feature);

  /// Starts the purchase flow. Returns true once access is granted.
  Future<bool> purchase(PaidFeature feature);

  /// Re-applies purchases made on another device or before a reinstall.
  Future<void> restore();
}

/// Thrown when a paid feature is used without access.
abstract class PaymentRequired implements Exception {
  PaidFeature get feature;
}

/// Chat with the clinic's single doctor. A paid feature: every call throws
/// [PaymentRequired] unless [EntitlementRepository.hasAccess] is true for
/// [PaidFeature.doctorChat].
abstract class DoctorChatRepository {
  /// The one doctor every patient talks to.
  Future<Person> doctor();

  /// Newest first, messages sent before [before] when given (loading earlier messages).
  Future<Paged<ChatMessage>> history({int limit = 50, DateTime? before});

  /// The newest [limit] messages, oldest first: first as they are, then again every time a
  /// message is added or saved (the conversation's real-time listener, no polling). A message
  /// the patient is sending is in it at once, with [ChatMessage.pending], under the id given to
  /// [send]. Errors: [PaymentRequired], AppException.
  Stream<List<ChatMessage>> watch({int limit = 50});

  /// A new message id, made on the phone, so the message can be shown before it is saved.
  String newMessageId();

  /// Saves the message [text] under [id] (from [newMessageId]). Completes when the server has
  /// stored it; sending the same [id] again after a failure never stores it twice.
  Future<void> send(String id, String text);

  Future<bool> hasUnread();

  Future<void> markRead();
}

/// The medical instructions the patient's doctor wrote, newest first. Not
/// behind the paid chat: they are part of the care.
abstract class DoctorInstructionRepository {
  /// Throws `AppException('chat_no_doctor')` when the patient is not linked to a doctor yet.
  Future<List<DoctorInstruction>> list();
}

/// The prescriptions the patient's doctor sent: every version, current and past, in no set order.
abstract class PrescriptionRepository {
  /// Throws `AppException('chat_no_doctor')` when the patient is not linked to a doctor yet.
  Future<List<Prescription>> list();
}

/// The doses the patient marked as taken. The doctor's dashboard counts them for the adherence.
abstract class DoseRepository {
  /// The [DoseSlot.key] of every dose marked as taken on [day].
  Future<Set<String>> takenOn(DateTime day);

  /// Marks [slot] as taken, or as not taken (when it was marked by mistake).
  Future<void> setTaken(DoseSlot slot, bool taken);
}

/// The patient's weight records (scale and manual). Only the patient and, through the
/// backend, their linked doctor can read them; caregivers cannot.
abstract class WeightRepository {
  /// Newest first, readings measured before [before] when given.
  Future<Paged<WeightReading>> history({int limit = 50, DateTime? before});

  /// The newest reading, or null when there is none.
  Future<WeightReading?> latest();

  /// Stores [r] and returns the saved copy (with its id), or null when the same
  /// reading (same source and second) is already stored. Throws
  /// `AppException('v_weight')` when [r] is not valid.
  Future<WeightReading?> add(WeightReading r);
}

/// Every repository the screens use, handed down the widget tree.
class Repositories {
  const Repositories({
    required this.reminders,
    required this.glucose,
    required this.alerts,
    required this.doctorChat,
    required this.instructions,
    required this.prescriptions,
    required this.doses,
    required this.weights,
    required this.entitlements,
    this.healthReports,
    this.doctorConnection,
  });

  final ReminderRepository reminders;
  final GlucoseRepository glucose;
  final AlertRepository alerts;
  final DoctorChatRepository doctorChat;
  final DoctorInstructionRepository instructions;
  final PrescriptionRepository prescriptions;
  final DoseRepository doses;
  final WeightRepository weights;
  final EntitlementRepository entitlements;

  /// The automatic health reports (backend API). Null: the screens use the real backend
  /// client with the signed-in patient's token; tests put a fake here.
  final HealthReportsApi? healthReports;

  /// Whether the patient is connected to their doctor (the conversation's `unlinkedAt`). Null: the screens read it
  /// from Firestore (`FirestoreDoctorConnection`); tests put a fake here.
  final DoctorConnectionApi? doctorConnection;
}

class RepositoryScope extends InheritedWidget {
  const RepositoryScope({super.key, required this.repos, required super.child});
  final Repositories repos;

  @override
  bool updateShouldNotify(RepositoryScope old) => repos != old.repos;
}

extension RepositoryContext on BuildContext {
  Repositories get repos =>
      getInheritedWidgetOfExactType<RepositoryScope>()!.repos;
}
