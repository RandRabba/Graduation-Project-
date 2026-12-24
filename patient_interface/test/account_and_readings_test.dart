// Forgot password, change password, and deleting a reading that was entered by mistake.
// No extra package: the Firebase objects are small hand-written fakes.
// ignore_for_file: subtype_of_sealed_class
import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/app_state.dart';
import 'package:patient_interface/auth.dart';
import 'package:patient_interface/auth_screen.dart';
import 'package:patient_interface/common.dart';
import 'package:patient_interface/demo_data.dart';
import 'package:patient_interface/glucose_history_screen.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/models.dart';
import 'package:patient_interface/repositories.dart';
import 'package:patient_interface/simulator_inbox.dart' show kSimulatorSource;
import 'package:patient_interface/theme.dart';

import 'glucose_trend_test.dart' show FakeGlucoseRepository;

// ---- Firebase fakes ------------------------------------------------------------------

class _FakeCredential extends Fake implements UserCredential {}

/// The signed-in Firebase user: records what the app asks of it, in order.
class _FakeUser extends Fake implements User {
  _FakeUser({this.email = 'omar@example.com'});

  @override
  final String? email;

  final calls = <String>[];
  FirebaseAuthException? reauthFails, updateFails;

  @override
  Future<UserCredential> reauthenticateWithCredential(
    AuthCredential credential,
  ) async {
    calls.add('reauth');
    if (reauthFails != null) throw reauthFails!;
    return _FakeCredential();
  }

  @override
  Future<void> updatePassword(String newPassword) async {
    calls.add('update:$newPassword');
    if (updateFails != null) throw updateFails!;
  }
}

class _FakeAuth extends Fake implements FirebaseAuth {
  _FakeAuth({this.user});

  final _FakeUser? user;
  final resetsTo = <String>[];
  FirebaseAuthException? resetFails;

  @override
  User? get currentUser => user;

  // Only the reset call is faked, and by name, so a change of its optional
  // parameters in a later firebase_auth does not break this test.
  @override
  dynamic noSuchMethod(Invocation invocation) {
    if (invocation.memberName == #sendPasswordResetEmail) {
      resetsTo.add(invocation.namedArguments[#email] as String);
      final failure = resetFails;
      return failure == null
          ? Future<void>.value()
          : Future<void>.error(failure);
    }
    return super.noSuchMethod(invocation);
  }
}

FirebaseAuthException _fail(String code) => FirebaseAuthException(code: code);

Matcher _throwsKey(String key) =>
    throwsA(isA<AppException>().having((e) => e.key, 'key', key));

// ---- Widget hosts --------------------------------------------------------------------

MaterialApp _app(Widget home) => MaterialApp(
  theme: buildTheme(Brightness.light),
  supportedLocales: L10n.supported,
  localizationsDelegates: GlobalMaterialLocalizations.delegates,
  home: home,
);

Widget _authHost(Widget home, AuthSession session) => AppScope<AuthSession>(
  notifier: session,
  child: AppScope<AppSettings>(notifier: AppSettings(), child: _app(home)),
);

/// A first page with one button that opens [page], so the page can pop back.
Widget _opener(Widget page) => Builder(
  builder: (context) => Scaffold(
    body: Center(
      child: TextButton(
        onPressed: () => Navigator.of(
          context,
        ).push(MaterialPageRoute<void>(builder: (_) => page)),
        child: const Text('open'),
      ),
    ),
  ),
);

void _tall(WidgetTester tester) {
  tester.view.physicalSize = const Size(1200, 3000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
}

const _dontMatch = 'Passwords don’t match.';

void main() {
  // ---- AuthSession.sendPasswordReset -------------------------------------------------
  group('AuthSession.sendPasswordReset', () {
    test('sends the link to the address without its spaces', () async {
      final auth = _FakeAuth();
      await AuthSession(auth: auth).sendPasswordReset('  omar@example.com ');
      expect(auth.resetsTo, ['omar@example.com']);
    });

    test('an address with no account answers like any other', () async {
      final auth = _FakeAuth()..resetFails = _fail('user-not-found');
      await AuthSession(auth: auth).sendPasswordReset('nobody@example.com');
      expect(auth.resetsTo, ['nobody@example.com']);
    });

    test('a malformed address, a bad network and too many tries', () async {
      for (final (code, key) in [
        ('invalid-email', 'v_email'),
        ('network-request-failed', 'error_network'),
        ('too-many-requests', 'err_many'),
        ('something-else', 'error_generic'),
      ]) {
        final auth = _FakeAuth()..resetFails = _fail(code);
        await expectLater(
          AuthSession(auth: auth).sendPasswordReset('a@b.co'),
          _throwsKey(key),
          reason: code,
        );
      }
    });
  });

  // ---- AuthSession.changePassword ----------------------------------------------------
  group('AuthSession.changePassword', () {
    test('checks the current password first, then sets the new one', () async {
      final user = _FakeUser();
      await AuthSession(
        auth: _FakeAuth(user: user),
      ).changePassword(current: 'Oldpass12', next: 'Newpass99');
      expect(user.calls, ['reauth', 'update:Newpass99']);
    });

    test('a wrong current password changes nothing', () async {
      for (final code in ['wrong-password', 'invalid-credential']) {
        final user = _FakeUser()..reauthFails = _fail(code);
        await expectLater(
          AuthSession(
            auth: _FakeAuth(user: user),
          ).changePassword(current: 'nope', next: 'Newpass99'),
          _throwsKey('err_cur_pw'),
          reason: code,
        );
        expect(user.calls, ['reauth'], reason: '$code: no update after it');
      }
    });

    test('other Firebase failures are translated', () async {
      final weak = _FakeUser()..updateFails = _fail('weak-password');
      await expectLater(
        AuthSession(
          auth: _FakeAuth(user: weak),
        ).changePassword(current: 'Oldpass12', next: 'abc'),
        _throwsKey('v_password_len'),
      );
      final offline = _FakeUser()
        ..reauthFails = _fail('network-request-failed');
      await expectLater(
        AuthSession(
          auth: _FakeAuth(user: offline),
        ).changePassword(current: 'Oldpass12', next: 'Newpass99'),
        _throwsKey('error_network'),
      );
    });

    test(
      'nobody signed in, or a user without an email, does nothing',
      () async {
        await expectLater(
          AuthSession(
            auth: _FakeAuth(),
          ).changePassword(current: 'Oldpass12', next: 'Newpass99'),
          _throwsKey('error_generic'),
        );
        final noMail = _FakeUser(email: null);
        await expectLater(
          AuthSession(
            auth: _FakeAuth(user: noMail),
          ).changePassword(current: 'Oldpass12', next: 'Newpass99'),
          _throwsKey('error_generic'),
        );
        expect(noMail.calls, isEmpty);
      },
    );
  });

  // ---- Forgot password screens -------------------------------------------------------
  group('Forgot password', () {
    testWidgets('the sign-in screen offers it, with the typed address', (
      tester,
    ) async {
      _tall(tester);
      await tester.pumpWidget(
        _authHost(const LoginScreen(), AuthSession(auth: _FakeAuth())),
      );
      await tester.enterText(
        find.byType(TextFormField).first,
        ' omar@example.com ',
      );
      await tester.tap(find.text('Forgot password?'));
      await tester.pumpAndSettle();
      expect(find.text('Reset your password'), findsOneWidget);
      expect(find.text('omar@example.com'), findsOneWidget);
    });

    testWidgets('an empty address is refused before anything is sent', (
      tester,
    ) async {
      _tall(tester);
      final auth = _FakeAuth();
      await tester.pumpWidget(
        _authHost(const ForgotPasswordScreen(), AuthSession(auth: auth)),
      );
      await tester.tap(find.text('Send reset link'));
      await tester.pumpAndSettle();
      expect(find.text('This field is required.'), findsOneWidget);
      expect(auth.resetsTo, isEmpty);
    });

    testWidgets('sending shows the same neutral answer for any address', (
      tester,
    ) async {
      _tall(tester);
      final auth = _FakeAuth()..resetFails = _fail('user-not-found');
      await tester.pumpWidget(
        _authHost(
          const ForgotPasswordScreen(initialEmail: 'nobody@example.com'),
          AuthSession(auth: auth),
        ),
      );
      await tester.tap(find.text('Send reset link'));
      await tester.pumpAndSettle();
      expect(auth.resetsTo, ['nobody@example.com']);
      expect(find.textContaining('If an account exists for'), findsOneWidget);
      expect(find.byType(ErrorBanner), findsNothing);
      expect(find.text('Send reset link'), findsNothing);
      expect(find.text('Back to sign in'), findsOneWidget);
    });

    testWidgets('a network failure is shown and the form stays', (
      tester,
    ) async {
      _tall(tester);
      final auth = _FakeAuth()..resetFails = _fail('network-request-failed');
      await tester.pumpWidget(
        _authHost(
          const ForgotPasswordScreen(initialEmail: 'omar@example.com'),
          AuthSession(auth: auth),
        ),
      );
      await tester.tap(find.text('Send reset link'));
      await tester.pumpAndSettle();
      expect(find.byType(ErrorBanner), findsOneWidget);
      expect(find.text('Send reset link'), findsOneWidget);
      expect(find.textContaining('If an account exists for'), findsNothing);
    });
  });

  // ---- Change password screen --------------------------------------------------------
  group('Change password screen', () {
    late _FakeUser user;

    Future<void> open(WidgetTester tester) async {
      _tall(tester);
      await tester.pumpWidget(
        _authHost(
          _opener(const ChangePasswordScreen()),
          AuthSession(auth: _FakeAuth(user: user)),
        ),
      );
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();
    }

    Future<void> fill(
      WidgetTester tester, {
      String current = 'Oldpass12',
      String next = 'Newpass99',
      String? confirm,
    }) async {
      final fields = find.byType(TextFormField);
      await tester.enterText(fields.at(0), current);
      await tester.enterText(fields.at(1), next);
      await tester.enterText(fields.at(2), confirm ?? next);
      await tester.tap(find.text('Update password'));
      await tester.pumpAndSettle();
    }

    setUp(() => user = _FakeUser());

    testWidgets('a valid change goes through and closes the screen', (
      tester,
    ) async {
      await open(tester);
      await fill(tester);
      expect(user.calls, ['reauth', 'update:Newpass99']);
      expect(find.byType(ChangePasswordScreen), findsNothing);
      expect(find.text('Your password was changed.'), findsOneWidget);
    });

    testWidgets('a confirmation that differs sends nothing', (tester) async {
      await open(tester);
      await fill(tester, confirm: 'Newpass98');
      expect(find.text(_dontMatch), findsOneWidget);
      expect(user.calls, isEmpty);
    });

    testWidgets('the app rule for the new password is enforced', (
      tester,
    ) async {
      await open(tester);
      await fill(tester, next: 'short1');
      expect(find.text('Use at least 8 characters.'), findsOneWidget);
      expect(user.calls, isEmpty);
    });

    testWidgets('the new password must differ from the current one', (
      tester,
    ) async {
      await open(tester);
      await fill(tester, current: 'Samepass12', next: 'Samepass12');
      expect(
        find.text('Choose a password different from the current one.'),
        findsOneWidget,
      );
      expect(user.calls, isEmpty);
    });

    testWidgets('a wrong current password is reported and the screen stays', (
      tester,
    ) async {
      user.reauthFails = _fail('wrong-password');
      await open(tester);
      await fill(tester);
      expect(find.text('Your current password is incorrect.'), findsOneWidget);
      expect(find.byType(ChangePasswordScreen), findsOneWidget);
      expect(user.calls, ['reauth']);
    });
  });

  // ---- Deleting a reading ------------------------------------------------------------
  final t = DateTime(2026, 12, 14, 12);
  final readings = [
    GlucoseReading(id: 'm1', value: 120, at: t, source: 'manual'),
    GlucoseReading(
      id: 's1',
      value: 47,
      at: t.subtract(const Duration(hours: 1)),
      source: kSimulatorSource,
    ),
    GlucoseReading(
      id: 'd1',
      value: 150,
      at: t.subtract(const Duration(hours: 2)),
      source: 'dexcom',
      sensor: 'G7',
    ),
    GlucoseReading(
      id: 'x1',
      value: 99,
      at: t.subtract(const Duration(hours: 3)),
      source: 'meter',
    ),
  ];

  group('GlucoseReading.canDelete', () {
    test('only what the patient typed, or the simulator made', () {
      for (final (source, deletable) in [
        ('manual', true),
        (kSimulatorSource, true),
        ('dexcom', false),
        ('meter', false),
        ('cgm', false),
        ('libre', false),
        ('other', false),
      ]) {
        final r = GlucoseReading(id: 'x', value: 100, at: t, source: source);
        expect(r.canDelete, deletable, reason: source);
      }
    });
  });

  group('Deleting in the data layer', () {
    test(
      'GlucoseTrendData.remove forgets one reading and tells listeners',
      () async {
        final repo = FakeGlucoseRepository(readings);
        final data = GlucoseTrendData();
        await data.load(repo, now: t);
        expect(data.readings.map((r) => r.id), contains('m1'));

        var notified = 0;
        data.addListener(() => notified++);
        data.remove('m1');
        expect(data.readings.map((r) => r.id), isNot(contains('m1')));
        expect(data.readings.length, 3);
        expect(notified, 1);

        data.remove('not-there'); // nothing to forget, nothing to announce
        expect(notified, 1);
      },
    );

    test('the demo repository really removes the reading', () async {
      final repo = DemoGlucoseRepository();
      final first = (await repo.history(limit: 50)).items.first;
      await repo.delete(first);
      final ids = (await repo.history(limit: 50)).items.map((r) => r.id);
      expect(ids, isNot(contains(first.id)));
    });
  });

  group('Glucose history screen', () {
    Future<({FakeGlucoseRepository repo, GlucoseTrendData trend})> open(
      WidgetTester tester,
    ) async {
      _tall(tester);
      final repo = FakeGlucoseRepository(readings);
      final trend = GlucoseTrendData();
      await trend.load(repo, now: t);
      final d = demoRepositories();
      await tester.pumpWidget(
        RepositoryScope(
          repos: Repositories(
            reminders: d.reminders,
            glucose: repo,
            alerts: d.alerts,
            doctorChat: d.doctorChat,
            prescriptions: d.prescriptions,
            doses: d.doses,
            weights: d.weights,
          ),
          child: AppScope<SensorSession>(
            notifier: SensorSession(),
            child: AppScope<GlucoseTrendData>(
              notifier: trend,
              child: AppScope<AlertInbox>(
                notifier: AlertInbox(d.alerts),
                child: _app(const GlucoseHistoryScreen()),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      return (repo: repo, trend: trend);
    }

    final deleteButtons = find.byTooltip('Delete reading');

    testWidgets('only manual and simulator readings have a delete button', (
      tester,
    ) async {
      await open(tester);
      expect(deleteButtons, findsNWidgets(2)); // the sensor and the meter: none
    });

    testWidgets('cancelling the question deletes nothing', (tester) async {
      final s = await open(tester);
      await tester.tap(deleteButtons.first);
      await tester.pumpAndSettle();
      expect(find.text('Delete this reading?'), findsOneWidget);
      expect(find.textContaining('The 120 mg/dL reading'), findsOneWidget);

      await tester.tap(find.text('Cancel'));
      await tester.pumpAndSettle();
      expect(s.repo.deleted, isEmpty);
      expect(deleteButtons, findsNWidgets(2));
      expect(s.trend.readings.map((r) => r.id), contains('m1'));
    });

    testWidgets(
      'confirming removes it from the list and from the Summary data',
      (tester) async {
        final s = await open(tester);
        await tester.tap(deleteButtons.first);
        await tester.pumpAndSettle();
        await tester.tap(find.widgetWithText(TextButton, 'Delete'));
        await tester.pumpAndSettle();

        expect(s.repo.deleted, ['m1']);
        expect(
          deleteButtons,
          findsNWidgets(1),
        ); // the simulator reading is left
        expect(s.trend.readings.map((r) => r.id), isNot(contains('m1')));
        expect(find.text('Reading deleted.'), findsOneWidget);
      },
    );

    testWidgets('a failed delete keeps the reading and says why', (
      tester,
    ) async {
      final s = await open(tester);
      s.repo.fail = const AppException('error_network');
      await tester.tap(deleteButtons.first);
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(TextButton, 'Delete'));
      await tester.pumpAndSettle();

      expect(s.repo.deleted, isEmpty);
      expect(deleteButtons, findsNWidgets(2));
      expect(s.trend.readings.map((r) => r.id), contains('m1'));
      expect(
        find.text(
          'Can’t reach the DMS server. Check your connection and try again.',
        ),
        findsOneWidget,
      );
    });
  });
}
