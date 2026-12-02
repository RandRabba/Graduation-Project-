import 'package:flutter_test/flutter_test.dart';

import 'package:caregiver_app/caregiver/caregiver.dart';
import 'package:caregiver_app/caregiver/services/glucose_math.dart';

/// A demo repository with three known alerts that records what the controller
/// asks it to store, the way a live backend would.
class _RecordingRepository extends MockCaregiverRepository {
  final List<List<String>> stored = <List<String>>[];

  static CaregiverAlert _alert(String id, {bool read = false}) => CaregiverAlert(
        id: id,
        kind: AlertKind.critLow,
        severity: AlertSeverity.critical,
        time: DateTime(2026, 12, 2, 13, 15),
        relatedReadingId: '',
        value: 45,
        read: read,
      );

  final List<CaregiverAlert> _alerts = <CaregiverAlert>[
    _alert('n1'),
    _alert('n2'),
    _alert('n3', read: true),
  ];

  @override
  List<CaregiverAlert> alerts(AccessLevel level) => _alerts;

  @override
  Future<void> markAlertsRead(List<String> ids) async => stored.add(List<String>.of(ids));
}

void main() {
  group('alertFromNotification keeps the read flag', () {
    final DateTime now = DateTime(2026, 12, 2, 13, 15);

    test('read is false unless the notification says so', () {
      expect(alertFromNotification(id: 'n', kind: 'sos', time: now)!.read, isFalse);
      expect(alertFromNotification(id: 'n', kind: 'sos', time: now, read: true)!.read, isTrue);
    });
  });

  group('read and unread alerts', () {
    late _RecordingRepository repo;
    late CaregiverController c;

    setUp(() {
      repo = _RecordingRepository();
      c = CaregiverController(repository: repo);
    });

    tearDown(() => c.dispose());

    test('an alert the backend already marked as read is not new', () {
      expect(c.isRead('n3'), isTrue);
      expect(c.isRead('n1'), isFalse);
      expect(c.unreadCount, 2);
    });

    test('opening an alert marks it read here and asks the backend to store it', () {
      c.markRead('n1');

      expect(c.isRead('n1'), isTrue);
      expect(c.unreadCount, 1);
      expect(repo.stored, <List<String>>[
        <String>['n1'],
      ]);
    });

    test('an alert that is already read is not stored again', () {
      c.markRead('n3');
      c.markRead('n1');
      c.markRead('n1');

      expect(repo.stored, <List<String>>[
        <String>['n1'],
      ]);
    });

    test('mark all as read stores only the alerts that were new', () {
      c.markAllRead();

      expect(c.unreadCount, 0);
      expect(repo.stored, <List<String>>[
        <String>['n1', 'n2'],
      ]);

      c.markAllRead();
      expect(repo.stored.length, 1, reason: 'nothing left to store');
    });
  });
}
