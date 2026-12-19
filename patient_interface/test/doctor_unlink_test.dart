// "Unlink Doctor": the connection read from the conversation's `unlinkedAt`, the backend call
// (POST /me/doctor/unlink), the doctor link screen's connected state and confirmation, the chat
// when the patient has unlinked, and the 409 of a code from another doctor.
import 'dart:convert';

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/demo_data.dart';
import 'package:patient_interface/doctor_chat_screen.dart';
import 'package:patient_interface/doctor_connection.dart';
import 'package:patient_interface/doctor_link.dart';
import 'package:patient_interface/doctor_link_screen.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/models.dart';
import 'package:patient_interface/repositories.dart';
import 'package:patient_interface/theme.dart';

import 'doctor_chat_live_test.dart' show FakeChat;
import 'weight_fakes.dart';

http.Response jsonResponse(int status, Object body) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json'},
);

Matcher failsWith(String key) =>
    throwsA(isA<AppException>().having((e) => e.key, 'key', key));

DoctorLinkService service(
  MockClient client, {
  Future<String?> Function()? token,
}) => DoctorLinkService(
  idToken: token ?? () async => 'token-1',
  client: client,
  baseUrl: 'http://backend.test/api/v1',
  timeout: const Duration(seconds: 5),
);

/// The connection the screens read; [states] are answered one after the other (the last one
/// again when they run out).
class FakeConnection implements DoctorConnectionApi {
  FakeConnection(this.states);
  final List<DoctorConnection> states;
  var reads = 0;

  @override
  Future<DoctorConnection> current() async {
    final i = reads < states.length ? reads : states.length - 1;
    reads++;
    return states[i];
  }
}

class FailingConnection implements DoctorConnectionApi {
  @override
  Future<DoctorConnection> current() async =>
      throw const AppException('error_network');
}

Widget app(
  Widget home,
  DoctorConnectionApi connection, {
  Locale locale = const Locale('en'),
  DoctorChatRepository? chat,
}) {
  final d = demoRepositories();
  return RepositoryScope(
    repos: Repositories(
      reminders: d.reminders,
      glucose: d.glucose,
      alerts: d.alerts,
      doctorChat: chat ?? d.doctorChat,
      instructions: d.instructions,
      prescriptions: d.prescriptions,
      doses: d.doses,
      weights: FakeWeightRepository(),
      entitlements: d.entitlements,
      doctorConnection: connection,
    ),
    child: MaterialApp(
      theme: buildTheme(Brightness.light),
      locale: locale,
      supportedLocales: L10n.supported,
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: home,
    ),
  );
}

/// The text of [key] in [locale], as the screens show it.
Future<String> textIn(WidgetTester tester, Locale locale, String key) async {
  late String text;
  await tester.pumpWidget(
    MaterialApp(
      locale: locale,
      supportedLocales: L10n.supported,
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: Builder(
        builder: (context) {
          text = context.tr(key);
          return const SizedBox();
        },
      ),
    ),
  );
  return text;
}

Future<void> phone(WidgetTester tester) async {
  tester.view.physicalSize = const Size(1080, 2400);
  tester.view.devicePixelRatio = 2.75;
  addTearDown(tester.view.reset);
}

void main() {
  // ---------------------------------------------------------------- the conversation's unlinkedAt

  group('connection from the conversation', () {
    test('only a real timestamp means unlinked', () {
      expect(connectionOf({'doctorUid': 'd1'}), DoctorConnection.linked);
      expect(connectionOf({'unlinkedAt': null}), DoctorConnection.linked);
      expect(
        connectionOf({'unlinkedAt': Timestamp.fromDate(DateTime(2026, 12, 19))}),
        DoctorConnection.unlinked,
      );
      expect(connectionOf({'unlinkedAt': '2026-12-19'}), DoctorConnection.linked);
      expect(connectionOf(null), DoctorConnection.none);
    });

    test('signed out: a session error, nothing read', () async {
      await expectLater(
        FirestoreDoctorConnection(uid: () => null).current(),
        failsWith('session_expired'),
      );
    });
  });

  // ---------------------------------------------------------------- POST /me/doctor/unlink

  group('DoctorLinkService.unlink', () {
    test('posts with the patient token and returns the count', () async {
      late http.Request seen;
      final svc = service(
        MockClient((request) async {
          seen = request;
          return jsonResponse(200, {'unlinked': 1});
        }),
      );
      expect(await svc.unlink(), 1);
      expect(seen.method, 'POST');
      expect(seen.url.toString(), 'http://backend.test/api/v1/me/doctor/unlink');
      expect(seen.headers['Authorization'], 'Bearer token-1');
    });

    test('a repeated call (nothing left to unlink) succeeds', () async {
      final svc = service(
        MockClient((_) async => jsonResponse(200, {'unlinked': 0})),
      );
      expect(await svc.unlink(), 0);
    });

    test('server answers become text keys', () async {
      final cases = {
        401: 'session_expired',
        403: 'error_generic',
        500: 'error_server',
        503: 'error_server',
      };
      for (final entry in cases.entries) {
        final svc = service(
          MockClient((_) async => jsonResponse(entry.key, {'detail': 'x'})),
        );
        await expectLater(svc.unlink(), failsWith(entry.value), reason: '${entry.key}');
      }
    });

    test('no connection is a network error', () async {
      final svc = service(MockClient((_) async => throw http.ClientException('off')));
      await expectLater(svc.unlink(), failsWith('error_network'));
    });

    test('signed out: nothing is sent', () async {
      var calls = 0;
      final svc = service(
        MockClient((_) async {
          calls++;
          return jsonResponse(200, {'unlinked': 1});
        }),
        token: () async => null,
      );
      await expectLater(svc.unlink(), failsWith('session_expired'));
      expect(calls, 0);
    });
  });

  // ---------------------------------------------------------------- redeem: another doctor

  group('redeem a code of another doctor', () {
    test('409 already_linked_to_another_doctor has its own message', () async {
      final svc = service(
        MockClient(
          (_) async => jsonResponse(409, {'detail': 'already_linked_to_another_doctor'}),
        ),
      );
      await expectLater(
        svc.redeem('DMS-2345-6789-AB'),
        failsWith('err_link_other_doctor'),
      );
    });

    test('any other 409 is the generic error', () async {
      for (final body in [
        {'detail': 'something_else'},
        {'other': 1},
      ]) {
        final svc = service(MockClient((_) async => jsonResponse(409, body)));
        await expectLater(
          svc.redeem('DMS-2345-6789-AB'),
          failsWith('error_generic'),
          reason: '$body',
        );
      }
      final svc = service(MockClient((_) async => http.Response('not json', 409)));
      await expectLater(svc.redeem('DMS-2345-6789-AB'), failsWith('error_generic'));
    });

    testWidgets('the message in both languages', (tester) async {
      expect(
        await textIn(tester, const Locale('en'), 'err_link_other_doctor'),
        contains('already linked to another doctor'),
      );
      expect(
        await textIn(tester, const Locale('ar'), 'err_link_other_doctor'),
        contains('مرتبط بطبيب آخر'),
      );
    });

    testWidgets('shown on the code form', (tester) async {
      await phone(tester);
      final svc = service(
        MockClient(
          (_) async => jsonResponse(409, {'detail': 'already_linked_to_another_doctor'}),
        ),
      );
      await tester.pumpWidget(
        app(DoctorLinkScreen(service: svc), FakeConnection([DoctorConnection.none])),
      );
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextFormField), 'DMS-2345-6789-AB');
      await tester.tap(find.text('Link with my doctor'));
      await tester.pumpAndSettle();
      expect(
        find.text(
          'Your account is already linked to another doctor. Unlink that doctor first, then enter the new code.',
        ),
        findsOneWidget,
      );
    });
  });

  // ---------------------------------------------------------------- the doctor link screen

  group('doctor link screen', () {
    final unlinkCalls = <http.Request>[];

    DoctorLinkService unlinkService({int status = 200}) {
      unlinkCalls.clear();
      return service(
        MockClient((request) async {
          unlinkCalls.add(request);
          return jsonResponse(status, status == 200 ? {'unlinked': 1} : {'detail': 'x'});
        }),
      );
    }

    testWidgets('connected: says so and offers Unlink Doctor, no code form', (tester) async {
      await phone(tester);
      await tester.pumpWidget(
        app(DoctorLinkScreen(service: unlinkService()), FakeConnection([DoctorConnection.linked])),
      );
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('doctor-connected')), findsOneWidget);
      expect(find.text('Connected to Doctor'), findsOneWidget);
      expect(find.text('Your account is linked to your doctor'), findsOneWidget);
      expect(find.text('Connected'), findsOneWidget);
      expect(find.text('Unlink Doctor'), findsOneWidget);
      expect(find.byType(TextFormField), findsNothing);
    });

    testWidgets('the confirmation, and Cancel does nothing', (tester) async {
      await phone(tester);
      final connection = FakeConnection([DoctorConnection.linked]);
      await tester.pumpWidget(app(DoctorLinkScreen(service: unlinkService()), connection));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('unlink-doctor')));
      await tester.pumpAndSettle();

      expect(find.text('Are you sure you want to unlink from your doctor?'), findsOneWidget);
      expect(
        find.text(
          'You will no longer be able to exchange messages or receive new prescriptions from this doctor. '
          'Your previous conversations and prescriptions will remain available as history.',
        ),
        findsOneWidget,
      );
      expect(find.text('Cancel'), findsOneWidget);
      expect(find.text('Confirm Unlink'), findsOneWidget);

      await tester.tap(find.byKey(const ValueKey('unlink-cancel')));
      await tester.pumpAndSettle();
      expect(unlinkCalls, isEmpty);
      expect(connection.reads, 1);
      expect(find.byKey(const ValueKey('doctor-connected')), findsOneWidget);
    });

    testWidgets('Confirm Unlink calls the backend, then shows the code form', (tester) async {
      await phone(tester);
      final connection = FakeConnection([DoctorConnection.linked, DoctorConnection.unlinked]);
      await tester.pumpWidget(app(DoctorLinkScreen(service: unlinkService()), connection));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('unlink-doctor')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('unlink-confirm')));
      await tester.pumpAndSettle();

      expect(unlinkCalls, hasLength(1));
      expect(unlinkCalls.single.url.path, '/api/v1/me/doctor/unlink');
      expect(connection.reads, 2); // read again after the unlink
      expect(find.text('You are no longer linked to your doctor.'), findsOneWidget);
      expect(find.byKey(const ValueKey('doctor-connected')), findsNothing);
      expect(find.byType(TextFormField), findsOneWidget);
    });

    testWidgets('a failed unlink says why and stays connected', (tester) async {
      await phone(tester);
      final connection = FakeConnection([DoctorConnection.linked]);
      await tester.pumpWidget(
        app(DoctorLinkScreen(service: unlinkService(status: 503)), connection),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('unlink-doctor')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('unlink-confirm')));
      await tester.pumpAndSettle();
      expect(unlinkCalls, hasLength(1));
      expect(connection.reads, 1);
      expect(find.byKey(const ValueKey('doctor-connected')), findsOneWidget);
      expect(find.text('Unlink Doctor'), findsOneWidget);
    });

    for (final state in [DoctorConnection.unlinked, DoctorConnection.none]) {
      testWidgets('${state.name}: the code form', (tester) async {
        await phone(tester);
        await tester.pumpWidget(app(DoctorLinkScreen(service: unlinkService()), FakeConnection([state])));
        await tester.pumpAndSettle();
        expect(find.byType(TextFormField), findsOneWidget);
        expect(find.text('Link with my doctor'), findsOneWidget);
        expect(find.text('Unlink Doctor'), findsNothing);
      });
    }

    testWidgets('the connection cannot be read: the code form', (tester) async {
      await phone(tester);
      await tester.pumpWidget(app(DoctorLinkScreen(service: unlinkService()), FailingConnection()));
      await tester.pumpAndSettle();
      expect(find.byType(TextFormField), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('in Arabic', (tester) async {
      await phone(tester);
      await tester.pumpWidget(
        app(
          DoctorLinkScreen(service: unlinkService()),
          FakeConnection([DoctorConnection.linked]),
          locale: const Locale('ar'),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('متصل بالطبيب'), findsOneWidget);
      expect(find.text('حسابك مرتبط بطبيبك'), findsOneWidget);
      expect(find.text('متصل'), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('unlink-doctor')));
      await tester.pumpAndSettle();
      expect(find.text('هل أنت متأكد أنك تريد إلغاء الربط مع طبيبك؟'), findsOneWidget);
      expect(find.text('تأكيد إلغاء الربط'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });

  // ---------------------------------------------------------------- the chat after an unlink

  group('chat after an unlink', () {
    final t0 = DateTime(2026, 12, 1, 9);
    final old = ChatMessage(
      id: 'm1',
      senderRole: 'doctor',
      text: 'Take your evening dose',
      at: t0,
      createdAt: utcIso(t0),
    );

    Future<FakeChat> open(WidgetTester tester, DoctorConnectionApi connection) async {
      await phone(tester);
      final chat = FakeChat();
      final d = demoRepositories();
      await d.entitlements.purchase(PaidFeature.doctorChat);
      await tester.pumpWidget(
        RepositoryScope(
          repos: Repositories(
            reminders: d.reminders,
            glucose: d.glucose,
            alerts: d.alerts,
            doctorChat: chat,
            instructions: d.instructions,
            prescriptions: d.prescriptions,
            doses: d.doses,
            weights: FakeWeightRepository(),
            entitlements: d.entitlements,
            doctorConnection: connection,
          ),
          child: MaterialApp(
            theme: buildTheme(Brightness.light),
            locale: const Locale('en'),
            supportedLocales: L10n.supported,
            localizationsDelegates: GlobalMaterialLocalizations.delegates,
            home: const DoctorChatScreen(),
          ),
        ),
      );
      await tester.pump();
      await tester.pump();
      chat.push([old]);
      await tester.pump();
      await tester.pump();
      return chat;
    }

    TextField input(WidgetTester tester) => tester.widget<TextField>(find.byType(TextField));

    testWidgets('unlinked: old messages stay, the input is disabled, with a note', (tester) async {
      final chat = await open(tester, FakeConnection([DoctorConnection.unlinked]));
      expect(find.text('Take your evening dose'), findsOneWidget);
      expect(find.byKey(const ValueKey('chat-unlinked-note')), findsOneWidget);
      expect(
        find.text('You are no longer linked to your doctor. You can read your previous messages.'),
        findsOneWidget,
      );
      expect(input(tester).enabled, isFalse);
      await tester.tap(find.byTooltip('Send'), warnIfMissed: false);
      await tester.pump();
      expect(chat.sent, isEmpty);
    });

    testWidgets('linked: the input works and there is no note', (tester) async {
      await open(tester, FakeConnection([DoctorConnection.linked]));
      expect(find.byKey(const ValueKey('chat-unlinked-note')), findsNothing);
      expect(input(tester).enabled, isTrue);
    });

    testWidgets('the connection cannot be read: the input is left as it is', (tester) async {
      await open(tester, FailingConnection());
      expect(find.byKey(const ValueKey('chat-unlinked-note')), findsNothing);
      expect(input(tester).enabled, isTrue);
      expect(tester.takeException(), isNull);
    });

    testWidgets('the note in Arabic', (tester) async {
      expect(
        await textIn(tester, const Locale('ar'), 'chat_unlinked_note'),
        'لم تعد مرتبطًا بطبيبك. يمكنك قراءة رسائلك السابقة.',
      );
    });
  });
}
