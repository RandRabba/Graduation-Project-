// The doctor chat screen is live: one real-time listener (DoctorChatRepository.watch), no polling;
// the patient's message shows at once and is reconciled with the listener's copy by its id.
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/demo_data.dart';
import 'package:patient_interface/doctor_chat_screen.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/models.dart';
import 'package:patient_interface/repositories.dart';
import 'package:patient_interface/theme.dart';

import 'weight_fakes.dart';

final t0 = DateTime(2026, 12, 1, 9);

ChatMessage msg(
  String id,
  String role,
  String text,
  DateTime at, {
  bool pending = false,
}) => ChatMessage(
  id: id,
  senderRole: role,
  text: text,
  at: at,
  createdAt: utcIso(at),
  pending: pending,
);

/// A stand-in for Firestore: the test pushes what the listener reports.
class FakeChat implements DoctorChatRepository {
  StreamController<List<ChatMessage>>? live;
  var listens = 0, cancels = 0, markReads = 0, ids = 0;
  final sent = <(String, String)>[];
  Completer<void>? gate;
  Object? sendError;

  void push(List<ChatMessage> list) => live!.add(list);

  @override
  Stream<List<ChatMessage>> watch({int limit = 50}) {
    listens++;
    live = StreamController<List<ChatMessage>>(onCancel: () => cancels++);
    return live!.stream;
  }

  @override
  String newMessageId() => 'new${++ids}';

  @override
  Future<void> send(String id, String text) async {
    sent.add((id, text));
    if (gate != null) await gate!.future;
    final e = sendError;
    if (e != null) throw e;
  }

  @override
  Future<Person> doctor() async =>
      const Person(id: 'd1', fullName: 'Dr. Test', email: '');

  @override
  Future<Paged<ChatMessage>> history({int limit = 50, DateTime? before}) =>
      throw UnimplementedError();

  @override
  Future<bool> hasUnread() async => false;

  @override
  Future<void> markRead() async => markReads++;
}

Future<void> open(WidgetTester tester, FakeChat chat) async {
  tester.view.physicalSize = const Size(1080, 2400);
  tester.view.devicePixelRatio = 2.75;
  addTearDown(tester.view.reset);
  final d = demoRepositories();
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
}

/// A patient who has not linked a doctor yet.
class NoDoctorChat extends FakeChat {
  @override
  Future<Person> doctor() async => throw const AppException('chat_no_doctor');
}

Finder bubble(String text) => find.text(text);

Future<void> type(WidgetTester tester, String text) async {
  await tester.enterText(find.byType(TextField), text);
  await tester.pump();
  await tester.tap(find.byTooltip('Send'));
  await tester.pump();
}

void main() {
  testWidgets(
    'a doctor message appears as soon as the listener has it, without polling',
    (tester) async {
      final chat = FakeChat();
      await open(tester, chat);
      expect(chat.listens, 1);
      chat.push([msg('a', 'patient', 'Hello doctor', t0)]);
      await tester.pump();
      expect(bubble('Hello doctor'), findsOneWidget);
      final readsAtOpen = chat.markReads;

      // no time passes: no timer is involved
      chat.push([
        msg('a', 'patient', 'Hello doctor', t0),
        msg(
          'b',
          'doctor',
          'Take 2 units less',
          t0.add(const Duration(minutes: 1)),
        ),
      ]);
      await tester.pump();
      expect(bubble('Take 2 units less'), findsOneWidget);
      expect(chat.markReads, readsAtOpen + 1, reason: 'seen while on screen');

      // the same list again (e.g. a metadata change): nothing doubles
      chat.push([
        msg('a', 'patient', 'Hello doctor', t0),
        msg(
          'b',
          'doctor',
          'Take 2 units less',
          t0.add(const Duration(minutes: 1)),
        ),
      ]);
      await tester.pump();
      expect(bubble('Take 2 units less'), findsOneWidget);
      expect(chat.listens, 1);
    },
  );

  testWidgets(
    'the patient message shows at once and once: optimistic, then the listener copy, then saved',
    (tester) async {
      final chat = FakeChat()..gate = Completer<void>();
      await open(tester, chat);
      chat.push([msg('a', 'doctor', 'How are you?', t0)]);
      await tester.pump();

      await type(tester, '  Much better  ');
      expect(bubble('Much better'), findsOneWidget);
      expect(find.text('Sending…'), findsOneWidget);
      expect(chat.sent, [('new1', 'Much better')]);

      // Firestore's local copy (pending), same id: still one bubble
      final now = DateTime.now();
      chat.push([
        msg('a', 'doctor', 'How are you?', t0),
        msg('new1', 'patient', 'Much better', now, pending: true),
      ]);
      await tester.pump();
      expect(bubble('Much better'), findsOneWidget);
      expect(find.text('Sending…'), findsOneWidget);

      // saved: the server's time, no "Sending…", still one bubble
      chat.gate!.complete();
      chat.push([
        msg('a', 'doctor', 'How are you?', t0),
        msg(
          'new1',
          'patient',
          'Much better',
          t0.add(const Duration(minutes: 3)),
        ),
      ]);
      await tester.pump();
      expect(bubble('Much better'), findsOneWidget);
      expect(find.text('Sending…'), findsNothing);
      expect(find.text('Not sent'), findsNothing);
    },
  );

  testWidgets(
    'a message that could not be saved says so; Retry saves it under the same id',
    (tester) async {
      final chat = FakeChat()..sendError = const AppException('error_network');
      await open(tester, chat);
      chat.push(const []);
      await tester.pump();

      await type(tester, 'Are you there?');
      await tester.pump();
      expect(find.text('Not sent'), findsOneWidget);
      expect(bubble('Are you there?'), findsOneWidget);

      chat.sendError = null;
      await tester.tap(find.text('Try again'));
      await tester.pump();
      expect(chat.sent, [
        ('new1', 'Are you there?'),
        ('new1', 'Are you there?'),
      ]);
      expect(find.text('Not sent'), findsNothing);
      chat.push([msg('new1', 'patient', 'Are you there?', t0)]);
      await tester.pump();
      expect(bubble('Are you there?'), findsOneWidget);
      expect(find.text('Sending…'), findsNothing);
    },
  );

  testWidgets(
    'messages are ordered by their time; the ones being sent stay last',
    (tester) async {
      final chat = FakeChat()..gate = Completer<void>();
      await open(tester, chat);
      chat.push([
        msg('x', 'doctor', 'second', t0.add(const Duration(minutes: 2))),
        msg('y', 'patient', 'first', t0),
      ]);
      await tester.pump();
      await type(tester, 'third');
      // a doctor message stored while "third" is being sent goes above it
      chat.push([
        msg('y', 'patient', 'first', t0),
        msg('x', 'doctor', 'second', t0.add(const Duration(minutes: 2))),
        msg('z', 'doctor', 'reply', t0.add(const Duration(minutes: 4))),
      ]);
      await tester.pump();
      double y(String s) => tester.getTopLeft(find.text(s)).dy;
      expect(y('first') < y('second'), isTrue);
      expect(y('second') < y('reply'), isTrue);
      expect(y('reply') < y('third'), isTrue);
      chat.gate!.complete();
    },
  );

  testWidgets(
    'a broken listener shows the error; Try again listens again; leaving stops listening',
    (tester) async {
      final chat = FakeChat();
      await open(tester, chat);
      chat.live!.addError(const AppException('error_network'));
      await tester.pump();
      expect(find.text('Try again'), findsOneWidget);
      await tester.tap(find.text('Try again'));
      await tester.pump();
      expect(chat.listens, 2);
      chat.push([msg('a', 'doctor', 'Back again', t0)]);
      await tester.pump();
      expect(bubble('Back again'), findsOneWidget);

      expect(doctorChatOnScreen.value, isTrue, reason: 'a push about it shows nothing');
      await tester.pumpWidget(const SizedBox());
      expect(chat.cancels, 2, reason: 'each listener is stopped');
      expect(doctorChatOnScreen.value, isFalse);
    },
  );

  testWidgets('the chat opens directly: nothing to unlock or buy', (
    tester,
  ) async {
    final chat = FakeChat();
    await open(tester, chat);
    chat.push([msg('a', 'doctor', 'Hello', t0)]);
    await tester.pump();
    expect(chat.listens, 1);
    expect(bubble('Hello'), findsOneWidget);
    expect(tester.widget<TextField>(find.byType(TextField)).enabled, isTrue);
    expect(
      find.textContaining(RegExp('paid|unlock|purchase', caseSensitive: false)),
      findsNothing,
    );
  });

  testWidgets('without a linked doctor the chat says to link first', (
    tester,
  ) async {
    final chat = NoDoctorChat();
    await open(tester, chat);
    expect(
      find.textContaining('You are not linked to a doctor yet.'),
      findsOneWidget,
    );
    expect(find.byType(TextField), findsNothing);
    expect(chat.listens, 0);
  });

  testWidgets('the demo chat is live too: a reply shows without reopening', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(1080, 2400);
    tester.view.devicePixelRatio = 2.75;
    addTearDown(tester.view.reset);
    final d = demoRepositories();
    await tester.pumpWidget(
      RepositoryScope(
        repos: d,
        child: MaterialApp(
          theme: buildTheme(Brightness.light),
          supportedLocales: L10n.supported,
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: const DoctorChatScreen(),
        ),
      ),
    );
    await tester.pumpAndSettle();
    await type(tester, 'Hi from the test');
    await tester.pumpAndSettle();
    expect(bubble('Hi from the test'), findsOneWidget);
    (d.doctorChat as DemoDoctorChatRepository).receiveFromDoctor(
      'Reply from the doctor',
    );
    await tester.pumpAndSettle();
    expect(bubble('Reply from the doctor'), findsOneWidget);
    expect(bubble('Hi from the test'), findsOneWidget);
  });
}
