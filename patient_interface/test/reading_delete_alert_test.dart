// Deleting a reading, the alert it raised and the caregiver's notification: what goes, what stays,
// and what the screen shows.
// The real repositories run on the small Firestore fake of firestore_reminders_test.dart.
import 'package:cloud_firestore/cloud_firestore.dart' show Timestamp;
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/app_state.dart';
import 'package:patient_interface/demo_data.dart';
import 'package:patient_interface/firestore_repositories.dart';
import 'package:patient_interface/glucose_history_screen.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/models.dart';
import 'package:patient_interface/repositories.dart';
import 'package:patient_interface/theme.dart';

import 'firestore_reminders_test.dart' show FakeDb;

final _t = DateTime(2026, 12, 14, 12);

const _readings = 'patients/p1/readings';
const _alerts = 'patients/p1/alerts';
const _sent = 'caregiverNotifications';

/// Stores a critical reading and its alert, as the app does.
void _put(FakeDb db, String id, String source, int hoursAgo) {
  final at = Timestamp.fromDate(_t.subtract(Duration(hours: hoursAgo)));
  db.docs['$_readings/$id'] = {'value': 300, 'at': at, 'source': source};
  _putAlert(db, id, 'critical_high', hoursAgo);
}

void _putAlert(FakeDb db, String id, String type, int hoursAgo) =>
    db.docs['$_alerts/$id'] = {
      'type': type,
      'message': '',
      'at': Timestamp.fromDate(_t.subtract(Duration(hours: hoursAgo))),
      'read': false,
    };

/// What the caregiver was sent about the reading [readingId] of [uid].
void _notify(FakeDb db, String readingId, {String uid = 'p1'}) =>
    db.docs['$_sent/${uid}_$readingId'] = {
      'patientUid': uid,
      'kind': 'critical_high',
      'readingId': readingId,
      'read': false,
    };

/// Two typed readings, one of the simulator and one of a sensor, each with its alert; an SOS, a
/// report alert, and what the caregiver was sent.
FakeDb _db() {
  final db = FakeDb();
  _put(db, 'manual-1', 'manual', 1);
  _put(db, 'manual-2', 'manual', 2);
  _put(db, 'simulator-1', 'simulator', 3);
  _put(db, 'dexcom-1', 'dexcom', 4);
  _putAlert(db, 'sos-1', 'emergency', 5);
  _putAlert(db, 'report-r1', 'report_ready', 6);
  _notify(db, 'manual-1');
  return db;
}

FirestoreGlucoseRepository _repo(FakeDb db) =>
    FirestoreGlucoseRepository(firestore: db, uid: () => 'p1');

GlucoseReading _reading(String id, String source) =>
    GlucoseReading(id: id, value: 300, at: _t, source: source);

void main() {
  group('Deleting a reading in Firestore', () {
    for (final (id, source) in [
      ('manual-1', 'manual'),
      ('simulator-1', 'simulator'),
    ]) {
      test('a $source reading goes with its own alert, and nothing else', () async {
        final db = _db();
        final before = {...db.docs.keys};
        await _repo(db).delete(_reading(id, source));
        // the other alerts, the SOS and the report stay; only manual-1 notified the caregiver
        expect(before.difference(db.docs.keys.toSet()), {
          '$_readings/$id',
          '$_alerts/$id',
          if (id == 'manual-1') '$_sent/p1_manual-1',
        });
      });
    }

    test('the alert of a reading with another source stays', () async {
      for (final source in ['dexcom', 'meter', 'cgm', 'libre', 'other', '']) {
        final db = _db();
        final before = {...db.docs.keys};
        await _repo(db).delete(_reading('dexcom-1', source));
        expect(before.difference(db.docs.keys.toSet()), {
          '$_readings/dexcom-1',
        }, reason: source);
      }
    });

    test('a reading that raised no alert is deleted alone', () async {
      final db = _db()
        ..docs.remove('$_alerts/manual-1')
        ..docs.remove('$_sent/p1_manual-1');
      final before = {...db.docs.keys};
      await _repo(db).delete(_reading('manual-1', 'manual'));
      expect(before.difference(db.docs.keys.toSet()), {'$_readings/manual-1'});
    });

    test('a failed reading delete is an error and leaves the alert', () async {
      final db = _db()..failDelete.add('$_readings/manual-1');
      final before = {...db.docs.keys};
      await expectLater(
        _repo(db).delete(_reading('manual-1', 'manual')),
        throwsA(isA<AppException>()),
      );
      expect(db.docs.keys.toSet(), before);
    });

    test('a failed alert delete does not make the delete fail', () async {
      final db = _db()..failDelete.add('$_alerts/manual-1');
      await _repo(db).delete(_reading('manual-1', 'manual'));
      expect(db.docs.containsKey('$_readings/manual-1'), isFalse);
      expect(db.docs.containsKey('$_alerts/manual-1'), isTrue);
    });
  });

  group("The caregiver's notification of a deleted reading", () {
    /// What is gone after deleting the reading [id].
    Future<Set<String>> gone(FakeDb db, String id, String source) async {
      final before = {...db.docs.keys};
      await _repo(db).delete(_reading(id, source));
      return before.difference(db.docs.keys.toSet());
    }

    /// Tries to delete manual-1, which must fail with [key] and delete nothing.
    Future<void> refused(FakeDb db, String key) async {
      final before = {...db.docs.keys};
      await expectLater(
        _repo(db).delete(_reading('manual-1', 'manual')),
        throwsA(isA<AppException>().having((e) => e.key, 'key', key)),
      );
      expect(db.docs.keys.toSet(), before);
    }

    for (final (id, source) in [
      ('manual-1', 'manual'),
      ('simulator-1', 'simulator'),
    ]) {
      test('goes with a $source reading; an SOS and the others stay', () async {
        final db = _db();
        for (final other in ['manual-1', 'manual-2', 'simulator-1', 'dexcom-1']) {
          _notify(db, other);
        }
        db.docs['$_sent/p1_sos-1'] = {
          'patientUid': 'p1',
          'kind': 'sos',
          'read': false,
        };
        expect(await gone(db, id, source), {
          '$_readings/$id',
          '$_alerts/$id',
          '$_sent/p1_$id',
        });
      });

      test('a $source reading without one goes with its alert only', () async {
        final db = _db()..docs.remove('$_sent/p1_$id');
        expect(await gone(db, id, source), {'$_readings/$id', '$_alerts/$id'});
      });
    }

    test('stays when the reading is from a sensor', () async {
      final db = _db();
      _notify(db, 'dexcom-1');
      expect(await gone(db, 'dexcom-1', 'dexcom'), {'$_readings/dexcom-1'});
    });

    test("goes with the reading when the patient's own alert is missing", () async {
      final db = _db()..docs.remove('$_alerts/manual-1');
      expect(await gone(db, 'manual-1', 'manual'), {
        '$_readings/manual-1',
        '$_sent/p1_manual-1',
      });
    });

    test('stays when it is old and does not name its reading', () async {
      final db = _db();
      db.docs['$_sent/p1_manual-1']!.remove('readingId');
      expect(await gone(db, 'manual-1', 'manual'), {
        '$_readings/manual-1',
        '$_alerts/manual-1',
      });
    });

    test('of another patient stays, even for the same reading id', () async {
      final db = _db();
      _notify(db, 'manual-1', uid: 'p2');
      expect(await gone(db, 'manual-1', 'manual'), {
        '$_readings/manual-1',
        '$_alerts/manual-1',
        '$_sent/p1_manual-1',
      });
    });

    test('cannot be looked up: an error, and nothing is deleted', () async {
      await refused(_db()..offline.add(_sent), 'error_network');
    });

    test('cannot be deleted: an error, and nothing is deleted', () async {
      await refused(_db()..failDelete.add('$_sent/p1_manual-1'), 'error_generic');
    });
  });

  test('the demo repository removes the alert of the deleted reading only', () async {
    final repo = DemoGlucoseRepository();
    Future<Set<String>> ids() async => {
      for (final a in (await repo.alerts.history(limit: 100)).items) a.id,
    };
    final before = await ids();
    final added = await repo.add([_reading('', 'manual')]);
    expect((await ids()).difference(before), {added.alerts.single.id});
    await repo.delete(added.created.single);
    expect(await ids(), before);
  });

  group('Glucose history screen', () {
    /// Opens the screen on [db], with the badge loaded.
    Future<AlertInbox> open(
      WidgetTester tester,
      FakeDb db, {
      Locale locale = const Locale('en'),
    }) async {
      tester.view.physicalSize = const Size(1200, 3000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final d = demoRepositories();
      final inbox = AlertInbox(
        FirestoreAlertRepository(firestore: db, uid: () => 'p1'),
      );
      await inbox.refresh();
      await tester.pumpWidget(
        RepositoryScope(
          repos: Repositories(
            reminders: d.reminders,
            glucose: _repo(db),
            alerts: d.alerts,
            doctorChat: d.doctorChat,
            prescriptions: d.prescriptions,
            doses: d.doses,
            weights: d.weights,
          ),
          child: AppScope<SensorSession>(
            notifier: SensorSession(),
            child: AppScope<GlucoseTrendData>(
              notifier: GlucoseTrendData(),
              child: AppScope<AlertInbox>(
                notifier: inbox,
                child: MaterialApp(
                  theme: buildTheme(Brightness.light),
                  locale: locale,
                  supportedLocales: const [Locale('en'), Locale('ar')],
                  localizationsDelegates: GlobalMaterialLocalizations.delegates,
                  home: const GlucoseHistoryScreen(),
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      return inbox;
    }

    /// Deletes the newest reading (manual-1).
    Future<void> deleteFirst(WidgetTester tester) async {
      await tester.tap(find.byTooltip('Delete reading').first);
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(TextButton, 'Delete'));
      await tester.pumpAndSettle();
    }

    testWidgets('the badge is refreshed after a deletion', (tester) async {
      final db = _db();
      final inbox = await open(tester, db);
      expect(inbox.unread, 6);
      await deleteFirst(tester);
      expect(find.text('Reading deleted.'), findsOneWidget);
      expect(inbox.unread, 5);
    });

    testWidgets('a failed alert delete still says the reading is deleted', (
      tester,
    ) async {
      final db = _db()..failDelete.add('$_alerts/manual-1');
      final inbox = await open(tester, db);
      await deleteFirst(tester);
      expect(find.text('Reading deleted.'), findsOneWidget);
      expect(find.byTooltip('Delete reading'), findsNWidgets(2));
      expect(inbox.unread, 6);
    });

    for (final (name, fail, key) in [
      (
        'looked up',
        (FakeDb db) => db.offline.add(_sent),
        'error_network',
      ),
      (
        'deleted',
        (FakeDb db) => db.failDelete.add('$_sent/p1_manual-1'),
        'error_generic',
      ),
    ]) {
      testWidgets(
        "when the caregiver's notification cannot be $name, the error shows and all stays",
        (tester) async {
          final db = _db();
          fail(db);
          final before = {...db.docs.keys};
          final inbox = await open(tester, db);
          await deleteFirst(tester);
          final screen = tester.element(find.byType(GlucoseHistoryScreen));
          expect(find.text(L10n.of(screen, key)), findsOneWidget);
          expect(find.text('Reading deleted.'), findsNothing);
          expect(find.byTooltip('Delete reading'), findsNWidgets(3));
          expect(inbox.unread, 6);
          expect(db.docs.keys.toSet(), before);
        },
      );
    }

    testWidgets('the question says what goes and what stays (EN)', (tester) async {
      await open(tester, _db());
      await tester.tap(find.byTooltip('Delete reading').first);
      await tester.pumpAndSettle();
      expect(
        find.textContaining(
          'Any alert it raised is removed from your notifications. '
          'If your caregiver was notified about it, that notification is removed too, '
          'but they may have already seen it.',
        ),
        findsOneWidget,
      );
    });

    testWidgets('the question says what goes and what stays (AR)', (tester) async {
      await open(tester, _db(), locale: const Locale('ar'));
      await tester.tap(find.byTooltip('حذف القراءة').first);
      await tester.pumpAndSettle();
      expect(
        find.textContaining(
          'وسيُزال من إشعاراتك أي تنبيه نتج عنها. '
          'وإذا كان مقدّم الرعاية قد تلقّى إشعارًا عنها فسيُزال أيضًا، '
          'لكن ربما يكون قد اطّلع عليه.',
        ),
        findsOneWidget,
      );
    });
  });
}
