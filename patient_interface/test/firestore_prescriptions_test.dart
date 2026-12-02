import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/firestore_conversation.dart';
import 'package:patient_interface/firestore_prescriptions.dart';
import 'package:patient_interface/models.dart';

Map<String, dynamic> stored([Map<String, dynamic> changes = const {}]) => {
  'doctorUid': 'doc1',
  'prescriptionId': 'rx-a-0',
  'versionId': 'rx-a-0@c1',
  'consultationId': 'c1',
  'drugName': 'Metformin',
  'dose': 500.0,
  'unit': 'mg',
  'route': 'oral',
  'frequency': 'twice_daily',
  'times': ['08:00', '19:00'],
  'startDate': '2026-11-27',
  'endDate': null,
  'status': 'active',
  ...changes,
};

Prescription rx({
  String status = 'active',
  DateTime? end,
  String drug = 'Metformin',
  DateTime? start,
}) => Prescription(
  id: '$drug@$status',
  drug: drug,
  dose: 500,
  unit: 'mg',
  route: 'oral',
  frequency: 'twice_daily',
  times: const ['08:00'],
  start: start ?? DateTime(2026, 11, 1),
  end: end,
  status: status,
);

void main() {
  final today = DateTime(2026, 11, 30, 14, 20);

  group('dates', () {
    test('a YYYY-MM-DD text is a local date', () {
      expect(parseDay('2026-11-27'), DateTime(2026, 11, 27));
    });

    test('anything else is not a date', () {
      for (final bad in [null, 5, '', '27/11/2026', '2026-13-01', '2026-02-30', '2026-1-5']) {
        expect(parseDay(bad), isNull, reason: '$bad');
      }
    });
  });

  group('reading a stored prescription', () {
    test('keeps everything the dashboard sent', () {
      final p = prescriptionFromData('rx-a-0@c1', stored())!;
      expect(p.id, 'rx-a-0@c1');
      expect(p.drug, 'Metformin');
      expect(p.dose, 500);
      expect(p.unit, 'mg');
      expect(p.route, 'oral');
      expect(p.frequency, 'twice_daily');
      expect(p.times, ['08:00', '19:00']);
      expect(p.start, DateTime(2026, 11, 27));
      expect(p.end, isNull);
      expect(p.status, 'active');
    });

    test('reads the moment of the consultation that started it, when it was sent', () {
      final at = DateTime(2026, 11, 30, 12, 20);
      expect(prescriptionFromData('a', stored({'startAt': Timestamp.fromDate(at)}))!.startAt, at);
      expect(prescriptionFromData('a', stored())!.startAt, isNull);
      expect(prescriptionFromData('a', stored({'startAt': 'noon'}))!.startAt, isNull);
    });

    test('a whole number stored as an int is still a dose', () {
      expect(prescriptionFromData('a', stored({'dose': 14}))!.dose, 14.0);
      expect(prescriptionFromData('a', stored({'dose': 0.5}))!.dose, 0.5);
    });

    test('has an end date for a course', () {
      final p = prescriptionFromData('a', stored({'endDate': '2026-12-04'}))!;
      expect(p.end, DateTime(2026, 12, 4));
    });

    test('trims the names and drops times that are not a clock time', () {
      final p = prescriptionFromData('a', stored({
        'drugName': '  Insulin glargine ',
        'unit': ' units ',
        'times': ['22:00', '7:30', '25:00', 8, null],
      }))!;
      expect(p.drug, 'Insulin glargine');
      expect(p.unit, 'units');
      expect(p.times, ['22:00']);
    });

    test('a medicine taken as needed has no times', () {
      final p = prescriptionFromData('a', stored({'frequency': 'as_needed', 'times': []}))!;
      expect(p.times, isEmpty);
    });

    test('skips the incomplete ones', () {
      for (final changes in <Map<String, dynamic>>[
        {'drugName': ''},
        {'drugName': 7},
        {'dose': 0},
        {'dose': '500'},
        {'unit': ' '},
        {'status': 'paused'},
        {'status': null},
        {'startDate': 'soon'},
        {'startDate': null},
      ]) {
        expect(prescriptionFromData('a', stored(changes)), isNull, reason: '$changes');
      }
    });
  });

  group('which prescriptions are taken now', () {
    test('an active one without an end is current', () {
      expect(rx().isCurrent(today), isTrue);
    });

    test('a course is current until its end day', () {
      expect(rx(end: DateTime(2026, 12, 4)).isCurrent(today), isTrue);
      expect(rx(end: DateTime(2026, 12, 1)).isCurrent(today), isTrue);
    });

    test('a course is over on its end day (not taken on it)', () {
      expect(rx(end: DateTime(2026, 11, 30)).isCurrent(today), isFalse);
      expect(rx(end: DateTime(2026, 11, 20)).isCurrent(today), isFalse);
    });

    test('stopped, replaced and completed ones are not current', () {
      for (final s in ['stopped', 'replaced', 'completed']) {
        expect(rx(status: s).isCurrent(today), isFalse, reason: s);
      }
    });

    test('an active course that has ended shows as completed', () {
      expect(rx(end: DateTime(2026, 11, 20)).statusOn(today), 'completed');
      expect(rx().statusOn(today), 'active');
      expect(rx(status: 'stopped').statusOn(today), 'stopped');
      expect(rx(status: 'replaced').statusOn(today), 'replaced');
    });
  });

  test('the current ones come first by name, the others newest first', () {
    final all = [
      rx(drug: 'Metformin', status: 'replaced', start: DateTime(2026, 10, 1)),
      rx(drug: 'metformin', start: DateTime(2026, 11, 9)),
      rx(drug: 'Gliclazide', status: 'stopped', start: DateTime(2026, 11, 3)),
      rx(drug: 'Insulin glargine', start: DateTime(2026, 10, 20)),
      rx(drug: 'Empagliflozin', start: DateTime(2026, 11, 10)),
    ];
    final parts = splitPrescriptions(all, today);
    expect(parts.current.map((p) => p.drug), ['Empagliflozin', 'Insulin glargine', 'metformin']);
    expect(parts.previous.map((p) => p.status), ['stopped', 'replaced']);
  });

  test('a dose is shown without a useless .0', () {
    expect(formatDose(500), '500');
    expect(formatDose(14.0), '14');
    expect(formatDose(0.5), '0.5');
    expect(formatDose(2.25), '2.25');
  });

  group('the conversation the prescriptions are found through', () {
    Map<String, dynamic> conv(DateTime? at) => {
      'doctorUid': 'doc',
      if (at != null) 'createdAt': Timestamp.fromDate(at),
    };

    test('is the newest one', () {
      final list = [
        conv(DateTime.utc(2026, 11, 1)),
        conv(DateTime.utc(2026, 11, 20)),
        conv(DateTime.utc(2026, 11, 10)),
      ];
      expect(newestConversationIndex(list), 1);
    });

    test('one without a time is the oldest', () {
      expect(newestConversationIndex([conv(null), conv(DateTime.utc(2026, 11, 1))]), 1);
      expect(newestConversationIndex([conv(DateTime.utc(2026, 11, 1)), conv(null)]), 0);
      expect(newestConversationIndex([conv(null), conv(null)]), 0);
    });

    test('the only one is the one', () {
      expect(newestConversationIndex([conv(DateTime.utc(2026, 11, 1))]), 0);
    });
  });
}
