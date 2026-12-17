// The patient's automatic health reports: the backend client (lib/health_reports.dart), the
// Health Reports and report viewer screens (reports go to the linked doctor automatically: no
// sharing settings), the link-code notice, the "report ready" notification, Arabic / right to
// left, and errors. No real backend, Firebase or PDF renderer is used.
import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/app_state.dart';
import 'package:patient_interface/demo_data.dart';
import 'package:patient_interface/doctor_link_screen.dart';
import 'package:patient_interface/health_reports.dart';
import 'package:patient_interface/health_reports_screen.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/models.dart';
import 'package:patient_interface/notifications_screen.dart';
import 'package:patient_interface/repositories.dart';
import 'package:patient_interface/theme.dart';

import 'weight_fakes.dart';

final _pdf = Uint8List.fromList(utf8.encode('%PDF-1.4 a report'));

HealthReport report(
  String id, {
  bool sent = false,
  bool test = false,
  int firstDay = 27,
}) => HealthReport(
  id: id,
  firstDay: DateTime(2026, 11, firstDay),
  lastDay: DateTime(2026, 11, firstDay).add(const Duration(days: 13)),
  generatedAt: DateTime(2026, 12, 11, 3, 5),
  sentToDoctor: sent,
  test: test,
);

class FakeReportsApi implements HealthReportsApi {
  List<HealthReport> list = [];
  Object? listError, pdfError;
  Completer<void>? gate;
  final calls = <String>[];

  @override
  Future<List<HealthReport>> reports() async {
    calls.add('reports');
    if (gate != null) await gate!.future;
    if (listError != null) throw listError!;
    return list;
  }

  @override
  Future<Uint8List> pdf(String reportId, {String lang = 'en'}) async {
    calls.add('pdf:$reportId:$lang');
    if (pdfError != null) throw pdfError!;
    return _pdf;
  }
}

class FakeAlerts implements AlertRepository {
  FakeAlerts(this.items);
  final List<AlertItem> items;
  final read = <String>[];

  @override
  Future<Paged<AlertItem>> history({int limit = 50, DateTime? before}) async =>
      _Page(items);

  @override
  Future<int> unreadCount() async => items.where((a) => !a.read).length;

  @override
  Future<void> markRead(String id) async => read.add(id);

  @override
  Future<void> markAllRead() async {}
}

class _Page implements Paged<AlertItem> {
  _Page(this.items);
  @override
  final List<AlertItem> items;
  @override
  DateTime? get nextBefore => null;
}

Repositories repos(FakeReportsApi api, {AlertRepository? alerts}) {
  final d = demoRepositories();
  return Repositories(
    reminders: d.reminders,
    glucose: d.glucose,
    alerts: alerts ?? d.alerts,
    doctorChat: d.doctorChat,
    instructions: d.instructions,
    prescriptions: d.prescriptions,
    doses: d.doses,
    weights: FakeWeightRepository(),
    entitlements: d.entitlements,
    healthReports: api,
  );
}

final shared = <(Uint8List, String)>[];

Widget app(
  Widget home,
  FakeReportsApi api, {
  Locale locale = const Locale('en'),
  AlertRepository? alerts,
}) => RepositoryScope(
  repos: repos(api, alerts: alerts),
  child: AppScope<AlertInbox>(
    notifier: AlertInbox(alerts ?? FakeAlerts([])),
    child: MaterialApp(
      theme: buildTheme(Brightness.light),
      locale: locale,
      supportedLocales: L10n.supported,
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: home,
    ),
  ),
);

/// The screen with a stand-in PDF view and share (the real ones need the platform).
Widget screen() => HealthReportsScreen(
  viewBuilder: (_, pdf) =>
      Text('PDF ${pdf.length} bytes', key: const ValueKey('pdf-view')),
  share: (pdf, name) async => shared.add((pdf, name)),
);

Future<void> phone(WidgetTester tester) async {
  tester.view.physicalSize = const Size(1080, 2400);
  tester.view.devicePixelRatio = 2.75;
  addTearDown(tester.view.reset);
}

void main() {
  setUp(shared.clear);

  // ---------------------------------------------------------------- the backend client

  group('HealthReportsService', () {
    HealthReportsService service(MockClient client, {String? token = 'tok'}) =>
        HealthReportsService(
          idToken: () async => token,
          client: client,
          baseUrl: 'https://api.test/api/v1',
        );

    test('lists reports with the patient token', () async {
      late http.Request seen;
      final s = service(
        MockClient((req) async {
          seen = req;
          return http.Response.bytes(
            utf8.encode(
              jsonEncode([
                {
                  'id': 'p1_2026-11-27',
                  'firstDay': '2026-11-27',
                  'lastDay': '2026-12-10',
                  'generatedAt': 1797300000,
                  'sentToDoctor': true,
                  'test': false,
                },
                {
                  'id': 'test_p1_20261215T1800',
                  'firstDay': '2026-12-02',
                  'lastDay': '2026-12-15',
                  'generatedAt': 1797359060,
                  'sentToDoctor': false,
                  'test': true,
                },
              ]),
            ),
            200,
          );
        }),
      );
      final list = await s.reports();
      expect(seen.url.toString(), 'https://api.test/api/v1/me/reports');
      expect(seen.headers['Authorization'], 'Bearer tok');
      expect(list.first.firstDay, DateTime(2026, 11, 27));
      expect(list.first.sentToDoctor, isTrue);
      expect(list.first.test, isFalse);
      expect(list.last.test, isTrue);
    });

    test('statuses become messages the screens show', () async {
      Future<String> keyFor(int code) async {
        try {
          await service(
            MockClient((_) async => http.Response('', code)),
          ).reports();
          return 'none';
        } on AppException catch (e) {
          return e.key;
        }
      }

      expect(await keyFor(401), 'session_expired');
      expect(await keyFor(404), 'report_not_found');
      expect(await keyFor(500), 'error_server');
      expect(await keyFor(403), 'error_generic');
      final offline = service(
        MockClient((_) async => throw http.ClientException('no')),
      );
      await expectLater(
        offline.reports(),
        throwsA(
          isA<AppException>().having((e) => e.key, 'key', 'error_network'),
        ),
      );
      await expectLater(
        service(
          MockClient((_) async => http.Response('[]', 200)),
          token: null,
        ).reports(),
        throwsA(
          isA<AppException>().having((e) => e.key, 'key', 'session_expired'),
        ),
      );
    });

    test(
      'a PDF is fetched by its encoded id, in the language asked for, and must be a PDF',
      () async {
        final urls = <Uri>[];
        final ok = service(
          MockClient((req) async {
            urls.add(req.url);
            return http.Response.bytes(
              _pdf,
              200,
              headers: {'content-type': 'application/pdf'},
            );
          }),
        );
        expect(await ok.pdf('p1_2026-11-27'), _pdf);
        await ok.pdf('p1_2026-11-27', lang: 'ar');
        await ok.pdf('p1_2026-11-27', lang: 'fr');
        expect(urls.first.path, '/api/v1/me/reports/p1_2026-11-27/pdf');
        expect([for (final u in urls) u.queryParameters['lang']], [
          'en',
          'ar',
          'en',
        ]);
        final html = service(
          MockClient((_) async => http.Response('<html>login</html>', 200)),
        );
        await expectLater(html.pdf('x'), throwsA(isA<AppException>()));
      },
    );
  });

  // ---------------------------------------------------------------- the reports screen

  group('HealthReportsScreen', () {
    testWidgets(
      'loading, then one explanation and the reports with period, date, status',
      (tester) async {
        await phone(tester);
        final api = FakeReportsApi()
          ..gate = Completer<void>()
          ..list = [
            report('r2', firstDay: 11, sent: true),
            report('r1', firstDay: 1),
            report('test_r0', firstDay: 15, test: true),
          ];
        await tester.pumpWidget(app(screen(), api));
        await tester.pump();
        expect(find.byType(CircularProgressIndicator), findsWidgets);
        api.gate!.complete();
        await tester.pumpAndSettle();
        expect(find.text('Health reports'), findsOneWidget);
        expect(
          find.text(
            'Your health reports are automatically sent to your linked doctor.',
          ),
          findsOneWidget,
        );
        expect(find.text('Nov 11 – Nov 24 2026'), findsOneWidget);
        expect(find.textContaining('Created Dec 11'), findsNWidgets(3));
        expect(find.text('Sent to your doctor'), findsOneWidget);
        expect(find.text('Available'), findsNWidgets(2));
        expect(find.text('TEST REPORT'), findsOneWidget);
        expect(find.text('Open PDF'), findsNWidgets(3));
        // no sharing settings, switches or consent anywhere
        expect(find.byType(Switch), findsNothing);
        expect(find.textContaining('Shar'), findsNothing);
      },
    );

    testWidgets('no reports yet: a clear empty state, no doctor needed', (
      tester,
    ) async {
      await phone(tester);
      await tester.pumpWidget(app(screen(), FakeReportsApi()));
      await tester.pumpAndSettle();
      expect(find.text('No reports yet'), findsOneWidget);
      expect(find.byKey(const ValueKey('reports-intro')), findsOneWidget);
    });

    testWidgets('a patient without a linked doctor still sees their reports', (
      tester,
    ) async {
      await phone(tester);
      final api = FakeReportsApi()..list = [report('r1')];
      await tester.pumpWidget(app(screen(), api));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('report-r1')), findsOneWidget);
      expect(find.text('Available'), findsOneWidget);
    });

    testWidgets('an error shows the reason and retries', (tester) async {
      await phone(tester);
      final api = FakeReportsApi()
        ..listError = const AppException('error_network');
      await tester.pumpWidget(app(screen(), api));
      await tester.pumpAndSettle();
      expect(find.text('Try again'), findsOneWidget);
      api
        ..listError = null
        ..list = [report('r1')];
      await tester.tap(find.text('Try again'));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('report-r1')), findsOneWidget);
    });

    testWidgets(
      'Open PDF loads it from the backend in the app language; share hands over the file',
      (tester) async {
        await phone(tester);
        final api = FakeReportsApi()..list = [report('p1_2026-11-27')];
        await tester.pumpWidget(app(screen(), api));
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const ValueKey('open-p1_2026-11-27')));
        await tester.pumpAndSettle();
        expect(api.calls, contains('pdf:p1_2026-11-27:en'));
        expect(find.byKey(const ValueKey('pdf-view')), findsOneWidget);
        await tester.tap(find.byKey(const ValueKey('report-share')));
        await tester.pumpAndSettle();
        expect(shared.single.$2, 'health-report-2026-11-27-2026-12-10.pdf');
        expect(shared.single.$1, _pdf);
      },
    );

    testWidgets('a test report is saved under a test file name', (
      tester,
    ) async {
      await phone(tester);
      final api = FakeReportsApi()..list = [report('test_x', test: true)];
      await tester.pumpWidget(app(screen(), api));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('open-test_x')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('report-share')));
      await tester.pumpAndSettle();
      expect(shared.single.$2, startsWith('test-report-'));
    });

    testWidgets('a report that cannot be opened shows the reason and a retry', (
      tester,
    ) async {
      await phone(tester);
      final api = FakeReportsApi()
        ..list = [report('r1')]
        ..pdfError = const AppException('report_not_found');
      await tester.pumpWidget(app(screen(), api));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('open-r1')));
      await tester.pumpAndSettle();
      expect(find.text('This report is not available.'), findsOneWidget);
      // share is not possible without the file
      expect(
        tester
            .widget<IconButton>(find.byKey(const ValueKey('report-share')))
            .onPressed,
        isNull,
      );
      api.pdfError = null;
      await tester.tap(find.text('Try again'));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('pdf-view')), findsOneWidget);
    });

    testWidgets('Arabic, right to left: translated, Arabic PDF, no overflow', (
      tester,
    ) async {
      await phone(tester);
      final api = FakeReportsApi()
        ..list = [report('r1', sent: true), report('test_r2', test: true)];
      await tester.pumpWidget(app(screen(), api, locale: const Locale('ar')));
      await tester.pumpAndSettle();
      expect(find.text('التقارير الصحية'), findsOneWidget);
      expect(
        find.text('يتم إرسال تقاريرك الصحية تلقائيًا إلى طبيبك المرتبط بحسابك.'),
        findsOneWidget,
      );
      expect(find.text('أُرسل إلى طبيبك'), findsOneWidget);
      expect(find.text('تقرير تجريبي'), findsOneWidget);
      expect(
        Directionality.of(tester.element(find.text('التقارير الصحية'))),
        TextDirection.rtl,
      );
      expect(tester.takeException(), isNull);
      await tester.tap(find.byKey(const ValueKey('open-r1')));
      await tester.pumpAndSettle();
      expect(api.calls, contains('pdf:r1:ar'));
    });

    testWidgets('the open button is announced to screen readers', (
      tester,
    ) async {
      await phone(tester);
      final handle = tester.ensureSemantics();
      final api = FakeReportsApi()..list = [report('r1')];
      await tester.pumpWidget(app(screen(), api));
      await tester.pumpAndSettle();
      expect(
        tester.getSemantics(find.byKey(const ValueKey('open-r1'))),
        matchesSemantics(
          label: 'Open PDF',
          isButton: true,
          hasTapAction: true,
          isEnabled: true,
          hasEnabledState: true,
          isFocusable: true,
          hasFocusAction: true,
        ),
      );
      handle.dispose();
    });
  });

  // ---------------------------------------------------------------- the link code notice

  group('linking a doctor', () {
    testWidgets('says, before linking, that reports will be shared', (
      tester,
    ) async {
      await phone(tester);
      await tester.pumpWidget(app(const DoctorLinkScreen(), FakeReportsApi()));
      await tester.pumpAndSettle();
      expect(
        find.text(
          'By linking your account with this doctor, your health reports will '
          'automatically be shared with them while the connection remains active.',
        ),
        findsOneWidget,
      );
      // shown above the button that links
      expect(
        tester.getTopLeft(find.byKey(const ValueKey('link-reports-notice'))).dy,
        lessThan(tester.getTopLeft(find.text('Link with my doctor')).dy),
      );
    });

    testWidgets('in Arabic', (tester) async {
      await phone(tester);
      await tester.pumpWidget(
        app(
          const DoctorLinkScreen(),
          FakeReportsApi(),
          locale: const Locale('ar'),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        find.text(
          'عند ربط حسابك بهذا الطبيب، ستتم مشاركة تقاريرك الصحية معه تلقائيًا '
          'طوال فترة بقاء الربط فعالًا.',
        ),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    });
  });

  // ---------------------------------------------------------------- the notification

  group('report ready notification', () {
    AlertItem alert({bool read = false}) => AlertItem(
      id: 'report-p1_2026-11-27',
      type: 'report_ready',
      message: 'Your health report for 2026-11-27 to 2026-12-10 is ready.',
      at: DateTime(2026, 12, 11, 3),
      read: read,
    );

    testWidgets('is shown in the app language and opens the reports', (
      tester,
    ) async {
      await phone(tester);
      final alerts = FakeAlerts([alert()]);
      final api = FakeReportsApi()..list = [report('p1_2026-11-27')];
      await tester.pumpWidget(
        app(const NotificationsScreen(), api, alerts: alerts),
      );
      await tester.pumpAndSettle();
      expect(find.text('Health report ready'), findsOneWidget);
      expect(
        find.text('Your new 14-day health report is ready to view.'),
        findsOneWidget,
      );
      expect(find.text('New'), findsOneWidget);
      await tester.tap(find.text('Health report ready'));
      await tester.pumpAndSettle();
      expect(alerts.read, ['report-p1_2026-11-27']);
      expect(
        find.text('Health reports'),
        findsOneWidget,
      ); // the reports screen opened
      expect(
        find.byKey(const ValueKey('report-p1_2026-11-27')),
        findsOneWidget,
      );
    });

    testWidgets('a read report alert still opens the reports', (tester) async {
      await phone(tester);
      final alerts = FakeAlerts([alert(read: true)]);
      await tester.pumpWidget(
        app(const NotificationsScreen(), FakeReportsApi(), alerts: alerts),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('Health report ready'));
      await tester.pumpAndSettle();
      expect(find.text('No reports yet'), findsOneWidget);
      expect(alerts.read, isEmpty);
    });

    testWidgets('in Arabic', (tester) async {
      await phone(tester);
      await tester.pumpWidget(
        app(
          const NotificationsScreen(),
          FakeReportsApi(),
          alerts: FakeAlerts([alert()]),
          locale: const Locale('ar'),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('التقرير الصحي جاهز'), findsOneWidget);
      expect(
        find.text('تقريرك الصحي الجديد لمدة 14 يومًا جاهز للعرض.'),
        findsOneWidget,
      );
    });
  });
}
