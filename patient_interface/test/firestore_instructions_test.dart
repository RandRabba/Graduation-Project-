import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/firestore_instructions.dart';
import 'package:patient_interface/models.dart';

void main() {
  final at = DateTime.utc(2026, 11, 30, 8, 54, 12);

  group('reading a stored instruction', () {
    test('keeps the text and the server time', () {
      final i = instructionFromData('i1', {
        'doctorUid': 'doc1',
        'text': 'Drink more water',
        'createdAt': Timestamp.fromDate(at),
      })!;
      expect(i.id, 'i1');
      expect(i.text, 'Drink more water');
      expect(i.at.toUtc(), at);
    });

    test('trims the text', () {
      final i = instructionFromData('i1', {
        'text': '  Rest today \n',
        'createdAt': Timestamp.fromDate(at),
      })!;
      expect(i.text, 'Rest today');
    });

    test('skips the incomplete ones', () {
      final time = Timestamp.fromDate(at);
      expect(instructionFromData('a', {'text': 'x'}), isNull);
      expect(instructionFromData('b', {'createdAt': time}), isNull);
      expect(instructionFromData('c', {'text': '  ', 'createdAt': time}), isNull);
      expect(instructionFromData('d', {'text': 7, 'createdAt': time}), isNull);
      expect(instructionFromData('e', {'text': 'x', 'createdAt': 'now'}), isNull);
    });
  });

  test('instructions are shown newest first', () {
    DoctorInstruction make(String id, int hours) => DoctorInstruction(
      id: id,
      text: id,
      at: at.add(Duration(hours: hours)),
    );
    final sorted = sortedInstructions([
      make('old', 0),
      make('new', 9),
      make('mid', 3),
    ]);
    expect(sorted.map((i) => i.id), ['new', 'mid', 'old']);
  });

  test('the limit of what is loaded', () {
    expect(kMaxInstructions, 100);
  });
}
