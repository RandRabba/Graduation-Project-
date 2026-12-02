/// Which doses the patient should take on a day, and the log of the ones they took.
///
/// Pure functions, no Firebase, so they can be tested and used by the demo data too. The log itself is in
/// firestore_doses.dart.
library;

import 'models.dart';

/// "2026-11-28": the day as the doctor's backend reads it (the log says the day and the clock time of the dose, not
/// an absolute moment, so a dose still matches when the phone is in another time zone than the clinic).
String doseDayText(DateTime day) =>
    '${day.year.toString().padLeft(4, '0')}-'
    '${day.month.toString().padLeft(2, '0')}-'
    '${day.day.toString().padLeft(2, '0')}';

/// The doses to take on [day], by time (then drug name).
///
/// Only the medications taken that day count: active, started, and the course not over. A medicine "as needed" has
/// no schedule, and a weekly one is due on the weekday it started. A dose due before the consultation that started
/// the medication (the same day, earlier) is not listed, when the dashboard sent that moment.
List<DoseSlot> dosesDueOn(Iterable<Prescription> prescriptions, DateTime day) {
  final date = DateTime(day.year, day.month, day.day);
  final slots = <DoseSlot>[];
  for (final p in prescriptions) {
    if (!p.isCurrent(date) ||
        p.start.isAfter(date) ||
        p.frequency == 'as_needed') {
      continue;
    }
    if (p.frequency == 'weekly') {
      // whole days between the two dates, counted in UTC so a daylight saving change cannot shift it
      final days = DateTime.utc(date.year, date.month, date.day)
          .difference(DateTime.utc(p.start.year, p.start.month, p.start.day))
          .inDays;
      if (days % 7 != 0) continue;
    }
    for (final time in p.times) {
      final startAt = p.startAt;
      if (startAt != null &&
          DateTime(
            date.year,
            date.month,
            date.day,
            int.parse(time.substring(0, 2)),
            int.parse(time.substring(3, 5)),
          ).isBefore(startAt)) {
        continue; // due before the consultation that started this medication
      }
      slots.add(
        DoseSlot(
          versionId: p.id,
          drug: p.drug,
          dose: p.dose,
          unit: p.unit,
          day: doseDayText(date),
          time: time,
        ),
      );
    }
  }
  slots.sort((a, b) {
    final byTime = a.time.compareTo(b.time);
    return byTime != 0
        ? byTime
        : a.drug.toLowerCase().compareTo(b.drug.toLowerCase());
  });
  return slots;
}

final _clock = RegExp(r'^([01]\d|2[0-3]):[0-5]\d$');
final _day = RegExp(r'^\d{4}-\d{2}-\d{2}$');

/// The [DoseSlot.key] of a stored log document, or null when it is not marked as taken or is incomplete.
String? takenKeyFromData(Map<String, dynamic> d) {
  final version = d['versionId'], day = d['day'], time = d['time'];
  if (d['taken'] != true ||
      version is! String ||
      version.isEmpty ||
      day is! String ||
      !_day.hasMatch(day) ||
      time is! String ||
      !_clock.hasMatch(time)) {
    return null;
  }
  return '${version}_${day}_$time';
}
