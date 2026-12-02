import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/demo_data.dart';
import 'package:patient_interface/doses.dart';
import 'package:patient_interface/models.dart';

Prescription rx({
  String id = 'rx-a@c1',
  String drug = 'Metformin',
  String frequency = 'twice_daily',
  List<String> times = const ['19:00', '08:00'],
  String status = 'active',
  DateTime? start,
  DateTime? end,
  DateTime? startAt,
}) => Prescription(
  id: id,
  drug: drug,
  dose: 500,
  unit: 'mg',
  route: 'oral',
  frequency: frequency,
  times: times,
  start: start ?? DateTime(2026, 11, 1),
  end: end,
  status: status,
  startAt: startAt,
);

final day = DateTime(2026, 11, 28, 15, 30); // a Saturday; the time of day does not matter

void main() {
  group('doseDayText', () {
    test('pads the month and the day', () {
      expect(doseDayText(DateTime(2026, 3, 5, 23, 59)), '2026-03-05');
      expect(doseDayText(DateTime(2026, 12, 31)), '2026-12-31');
    });
  });

  group('dosesDueOn', () {
    test('lists the doses of the day by time, with a key for the log', () {
      final slots = dosesDueOn([rx()], day);
      expect(slots.map((s) => s.time), ['08:00', '19:00']);
      expect(slots.first.key, 'rx-a@c1_2026-11-28_08:00');
      expect(slots.first.versionId, 'rx-a@c1');
      expect(slots.first.day, '2026-11-28');
    });

    test('puts two drugs at the same time in name order', () {
      final slots = dosesDueOn([
        rx(id: 'b', drug: 'Zinc', times: const ['08:00']),
        rx(id: 'a', drug: 'aspirin', times: const ['08:00']),
      ], day);
      expect(slots.map((s) => s.drug), ['aspirin', 'Zinc']);
    });

    test('skips what is not taken that day', () {
      final slots = dosesDueOn([
        rx(id: 'replaced', status: 'replaced', end: DateTime(2026, 11, 20)),
        rx(id: 'stopped', status: 'stopped'),
        rx(id: 'over', end: DateTime(2026, 11, 28)), // the course ends on that day: not taken on it
        rx(id: 'future', start: DateTime(2026, 11, 29)),
        rx(id: 'prn', frequency: 'as_needed'),
        rx(id: 'none', times: const []),
      ], day);
      expect(slots, isEmpty);
    });

    test('a course taken until tomorrow and one that starts today are due today', () {
      final slots = dosesDueOn([
        rx(id: 'short', end: DateTime(2026, 11, 29), times: const ['08:00']),
        rx(id: 'new', start: DateTime(2026, 11, 28), times: const ['09:00']),
      ], day);
      expect(slots.map((s) => s.versionId), ['short', 'new']);
    });

    test('skips the doses of the first day that were due before the consultation', () {
      final started = rx(
        times: const ['07:30', '12:20', '19:00'],
        start: DateTime(2026, 11, 28),
        startAt: DateTime(2026, 11, 28, 12, 20),
      );
      expect(dosesDueOn([started], day).map((s) => s.time), ['12:20', '19:00']);
      // the next day it is due from the morning again
      expect(
        dosesDueOn([started], DateTime(2026, 11, 29)).map((s) => s.time),
        ['07:30', '12:20', '19:00'],
      );
      // without that moment (an older prescription) only the day is known
      final older = rx(times: const ['07:30'], start: DateTime(2026, 11, 28));
      expect(dosesDueOn([older], day), hasLength(1));
    });

    test('a weekly medicine is due on the weekday it started', () {
      final weekly = rx(
        frequency: 'weekly',
        times: const ['08:00'],
        start: DateTime(2026, 11, 7), // a Saturday
      );
      expect(dosesDueOn([weekly], DateTime(2026, 11, 28)), hasLength(1));
      expect(dosesDueOn([weekly], DateTime(2026, 11, 21)), hasLength(1));
      expect(dosesDueOn([weekly], DateTime(2026, 11, 27)), isEmpty);
      expect(dosesDueOn([weekly], DateTime(2026, 11, 29)), isEmpty);
    });

    test('a weekly medicine still counts its weeks across a daylight saving change', () {
      final weekly = rx(
        frequency: 'weekly',
        times: const ['08:00'],
        start: DateTime(2026, 3, 1),
      );
      expect(dosesDueOn([weekly], DateTime(2026, 11, 1)), hasLength(1)); // 35 weeks later
      expect(dosesDueOn([weekly], DateTime(2026, 11, 2)), isEmpty);
    });
  });

  group('takenKeyFromData', () {
    Map<String, dynamic> log([Map<String, dynamic> changes = const {}]) => {
      'versionId': 'rx-a@c1',
      'day': '2026-11-28',
      'time': '08:00',
      'taken': true,
      ...changes,
    };

    test('is the key of the dose', () {
      expect(takenKeyFromData(log()), 'rx-a@c1_2026-11-28_08:00');
    });

    test('is null for a dose not taken or an incomplete log', () {
      expect(takenKeyFromData(log({'taken': false})), isNull);
      expect(takenKeyFromData(log({'taken': 'yes'})), isNull);
      expect(takenKeyFromData(log({'versionId': ''})), isNull);
      expect(takenKeyFromData(log({'versionId': 7})), isNull);
      expect(takenKeyFromData(log({'day': '28/11/2026'})), isNull);
      expect(takenKeyFromData(log({'time': '8:00'})), isNull);
      expect(takenKeyFromData(log({'time': '24:00'})), isNull);
      expect(takenKeyFromData({'taken': true}), isNull);
    });

    test('matches the key a slot is saved with', () {
      final slot = dosesDueOn([rx(times: const ['22:00'])], day).single;
      expect(
        takenKeyFromData({
          'versionId': slot.versionId,
          'day': slot.day,
          'time': slot.time,
          'taken': true,
        }),
        slot.key,
      );
    });
  });

  group('DemoDoseRepository', () {
    test('keeps the doses marked as taken, by day, and forgets the unmarked', () async {
      final repo = DemoDoseRepository();
      final today = dosesDueOn([rx()], day);
      final tomorrow = dosesDueOn([rx()], DateTime(2026, 11, 29));
      await repo.setTaken(today.first, true);
      await repo.setTaken(today.last, true);
      await repo.setTaken(tomorrow.first, true);
      expect(await repo.takenOn(day), {today.first.key, today.last.key});
      expect(await repo.takenOn(DateTime(2026, 11, 29)), {tomorrow.first.key});
      await repo.setTaken(today.first, false);
      expect(await repo.takenOn(day), {today.last.key});
    });
  });
}
