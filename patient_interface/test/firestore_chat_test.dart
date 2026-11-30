import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/firestore_chat.dart';

void main() {
  final at = DateTime.utc(2026, 11, 30, 8, 54, 12);

  group('the message the patient writes', () {
    test('has exactly the fields firestore.rules accepts', () {
      final data = chatMessageToData('p1', 'Hello doctor');
      expect(data.keys.toSet(), chatMessageKeys);
      expect(data['senderRole'], 'patient');
      expect(data['senderUid'], 'p1');
      expect(data['text'], 'Hello doctor');
    });

    test('the time is the server\'s, not the phone\'s', () {
      expect(chatMessageToData('p1', 'x')['createdAt'], isA<FieldValue>());
    });

    test('is trimmed', () {
      expect(chatMessageToData('p1', '  Hello \n')['text'], 'Hello');
    });

    test('the limit is the one of the rules and the backend', () {
      expect(kMaxChatText, 2000);
    });
  });

  group('reading a stored message', () {
    test('a doctor\'s message', () {
      final m = chatMessageFromData('m1', {
        'senderRole': 'doctor',
        'senderUid': 'd1',
        'text': 'Take 2 units less',
        'createdAt': Timestamp.fromDate(at),
      })!;
      expect(m.id, 'm1');
      expect(m.fromPatient, isFalse);
      expect(m.text, 'Take 2 units less');
      expect(m.at.toUtc(), at);
      expect(DateTime.parse(m.createdAt), at);
    });

    test('a patient\'s message', () {
      final m = chatMessageFromData('m2', {
        'senderRole': 'patient',
        'text': 'OK',
        'createdAt': Timestamp.fromDate(at),
      })!;
      expect(m.fromPatient, isTrue);
    });

    test('an incomplete document is skipped, not an error', () {
      final ok = {
        'senderRole': 'patient',
        'text': 'hi',
        'createdAt': Timestamp.fromDate(at),
      };
      expect(chatMessageFromData('a', {...ok, 'senderRole': 'robot'}), isNull);
      expect(chatMessageFromData('b', {...ok, 'text': '   '}), isNull);
      expect(chatMessageFromData('c', {...ok, 'text': 5}), isNull);
      expect(chatMessageFromData('d', {...ok, 'createdAt': null}), isNull);
      expect(chatMessageFromData('e', {...ok, 'createdAt': 'today'}), isNull);
      expect(chatMessageFromData('f', Map.of(ok)..remove('text')), isNull);
      expect(chatMessageFromData('g', const {}), isNull);
    });
  });

  group('the doctor of a conversation', () {
    test('comes from the stored name', () {
      final d = doctorFromConversation({
        'doctorUid': 'doc1',
        'doctorName': '  Dr. Test ',
      });
      expect(d.id, 'doc1');
      expect(d.fullName, 'Dr. Test');
      expect(d.specialty, isNull);
    });

    test('has a name even when none is stored', () {
      expect(doctorFromConversation({'doctorUid': 'doc1'}).fullName, 'Doctor');
      expect(
        doctorFromConversation({'doctorName': ''}).fullName,
        'Doctor',
      );
      expect(doctorFromConversation(const {}).id, '');
    });
  });
}
