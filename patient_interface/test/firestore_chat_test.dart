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
  group('the live conversation (listener)', () {
    final at2 = at.add(const Duration(minutes: 1));
    Map<String, dynamic> data(String role, String text, Object? time) => {
      'senderRole': role,
      'senderUid': 'x',
      'text': text,
      'createdAt': time,
    };

    test(
      'a message being saved has no server time yet: the phone\'s time, marked pending',
      () {
        final sentAt = DateTime(2026, 12, 1, 10);
        final m = chatMessageFromData(
          'p1',
          data('patient', 'Hello', null),
          pendingAt: sentAt,
        )!;
        expect(m.pending, isTrue);
        expect(m.at, sentAt);
        // once saved, the server's time
        final saved = chatMessageFromData(
          'p1',
          data('patient', 'Hello', Timestamp.fromDate(at)),
        )!;
        expect(saved.pending, isFalse);
        expect(saved.at.toUtc(), at);
      },
    );

    test(
      'newest first from Firestore, oldest first for the screen; incomplete ones skipped',
      () {
        final sentAt = DateTime.utc(2026, 12, 1, 12);
        final list = chatMessagesFromDocs(
          [
            (
              id: 'mine',
              data: data('patient', 'Sending this', null),
              pending: true,
            ),
            (
              id: 'b',
              data: data('doctor', 'Second', Timestamp.fromDate(at2)),
              pending: false,
            ),
            (
              id: 'broken',
              data: data('doctor', '', Timestamp.fromDate(at2)),
              pending: false,
            ),
            (
              id: 'a',
              data: data('patient', 'First', Timestamp.fromDate(at)),
              pending: false,
            ),
          ],
          {'mine': sentAt},
        );
        expect([for (final m in list) m.id], ['a', 'b', 'mine']);
        expect(list.last.pending, isTrue);
        expect(list.last.at, sentAt);
      },
    );

    test(
      'a stored message without a time is still skipped (only a pending one gets the phone\'s)',
      () {
        final list = chatMessagesFromDocs([
          (id: 'x', data: data('doctor', 'No time', null), pending: false),
        ], const {});
        expect(list, isEmpty);
      },
    );

    test('message ids are made on the phone, like Firestore\'s', () {
      final ids = {for (var i = 0; i < 200; i++) newChatMessageId()};
      expect(ids.length, 200);
      for (final id in ids) {
        expect(id, matches(RegExp(r'^[A-Za-z0-9]{20}$')));
      }
    });
  });
}
