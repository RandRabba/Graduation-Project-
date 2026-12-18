/// Pure functions that turn the reminders the patient app stores into what the
/// Reminders screen shows. No Firebase here, so they can be tested on their own.
library;

import '../models/models.dart';

/// One reminder as the patient app stores it, in
/// `patients/{uid}/reminders/{id}` (title, category, dueAt, repeat, enabled,
/// completed). [dueAt] is the first time it rings, in the phone's local time.
class ReminderInput {
  const ReminderInput({
    required this.title,
    required this.category,
    required this.dueAt,
    required this.repeat,
    required this.enabled,
    required this.completed,
  });

  final String title;

  /// glucose, meal, appointment or general (anything else counts as general).
  final String category;
  final DateTime dueAt;

  /// none, daily or weekly (anything else counts as one time).
  final String repeat;
  final bool enabled;
  final bool completed;
}

/// The patient app's category -> the type shown to the caregiver.
ReminderType reminderTypeFor(String? category) {
  switch (category) {
    case 'glucose':
      return ReminderType.glucose;
    case 'meal':
      return ReminderType.meal;
    case 'appointment':
      return ReminderType.appointment;
    default:
      return ReminderType.general;
  }
}

/// The patient app's `repeat` field -> how often it rings.
ReminderRepeat reminderRepeatFor(String? repeat) {
  switch (repeat) {
    case 'daily':
      return ReminderRepeat.daily;
    case 'weekly':
      return ReminderRepeat.weekly;
    default:
      return ReminderRepeat.once;
  }
}

/// When a reminder rings next, at or after [now]: [due] itself while it is
/// still ahead, then the next day or week for a repeating one. Null for a
/// one-time reminder that is already past. The same rule as the patient app.
DateTime? nextFire(DateTime due, ReminderRepeat repeat, DateTime now) {
  if (!due.isBefore(now)) return due;
  if (repeat == ReminderRepeat.once) return null;
  final int step = repeat == ReminderRepeat.daily ? 1 : 7;
  int n = now.difference(due).inDays ~/ step * step;
  DateTime at() =>
      DateTime(due.year, due.month, due.day + n, due.hour, due.minute);
  while (at().isBefore(now)) {
    n += step;
  }
  return at();
}

String _two(int n) => n.toString().padLeft(2, '0');

int _rank(ReminderStatus s) {
  switch (s) {
    case ReminderStatus.upcoming:
      return 0;
    case ReminderStatus.missed:
      return 1;
    case ReminderStatus.done:
      return 2;
    case ReminderStatus.off:
      return 3;
  }
}

/// The reminders as the caregiver sees them, at time [now].
///
/// The patient app records no "done today" for a repeating reminder, so the
/// status is only what it stores:
/// - done: the patient marked it done (the patient app stops it ringing);
/// - off: the patient switched it off;
/// - missed: a one-time reminder whose time has passed without being done;
/// - upcoming: everything else, including a daily or weekly one that is due
///   again, shown at its next time.
///
/// Upcoming first (soonest first), then missed, done and off.
List<Reminder> buildReminders(Iterable<ReminderInput> inputs, DateTime now) {
  final List<({Reminder reminder, DateTime at})> rows =
      <({Reminder reminder, DateTime at})>[];
  for (final ReminderInput i in inputs) {
    final ReminderRepeat repeat = reminderRepeatFor(i.repeat);
    final DateTime? next = nextFire(i.dueAt, repeat, now);
    final ReminderStatus status;
    if (i.completed) {
      status = ReminderStatus.done;
    } else if (!i.enabled) {
      status = ReminderStatus.off;
    } else if (next == null) {
      status = ReminderStatus.missed;
    } else {
      status = ReminderStatus.upcoming;
    }
    final DateTime shown = next ?? i.dueAt;
    rows.add((
      reminder: Reminder(
        name: LocalizedText(i.title, i.title),
        type: reminderTypeFor(i.category),
        time: '${_two(shown.hour)}:${_two(shown.minute)}',
        repeat: repeat,
        status: status,
        dueOn: repeat == ReminderRepeat.daily
            ? null
            : DateTime(shown.year, shown.month, shown.day),
      ),
      at: shown,
    ));
  }
  rows.sort((a, b) {
    final int byStatus = _rank(
      a.reminder.status,
    ).compareTo(_rank(b.reminder.status));
    if (byStatus != 0) return byStatus;
    final int byTime = a.at.compareTo(b.at);
    if (byTime != 0) return byTime;
    return a.reminder.name.en.compareTo(b.reminder.name.en);
  });
  return <Reminder>[for (final r in rows) r.reminder];
}
