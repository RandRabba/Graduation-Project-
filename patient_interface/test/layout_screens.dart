// The screens checked by layout_en_test.dart and layout_ar_test.dart, with made-up data, and the
// problems that are accepted on them.
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/app_state.dart';
import 'package:patient_interface/auth.dart';
import 'package:patient_interface/auth_screen.dart';
import 'package:patient_interface/caregiver_screen.dart';
import 'package:patient_interface/common.dart';
import 'package:patient_interface/demo_data.dart';
import 'package:patient_interface/doctor_connection.dart';
import 'package:patient_interface/doctor_link_screen.dart';
import 'package:patient_interface/glucose_history_screen.dart';
import 'package:patient_interface/health_reports.dart';
import 'package:patient_interface/health_reports_screen.dart';
import 'package:patient_interface/health_trends.dart';
import 'package:patient_interface/help_screen.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/main.dart';
import 'package:patient_interface/manual_reading.dart';
import 'package:patient_interface/meal_analysis.dart';
import 'package:patient_interface/meals_screen.dart';
import 'package:patient_interface/models.dart';
import 'package:patient_interface/my_medications_screen.dart';
import 'package:patient_interface/notifications.dart';
import 'package:patient_interface/notifications_screen.dart';
import 'package:patient_interface/profile_screen.dart';
import 'package:patient_interface/reminders_screen.dart';
import 'package:patient_interface/repositories.dart';
import 'package:patient_interface/scale_scanner.dart';
import 'package:patient_interface/scale_screen.dart';
import 'package:patient_interface/sensor_screen.dart';
import 'package:patient_interface/summary_screen.dart';
import 'package:patient_interface/theme.dart';
import 'package:patient_interface/weight.dart';
import 'package:patient_interface/weight_history_screen.dart';

import 'layout_check.dart';
import 'weight_fakes.dart' show FakeScaleScanner;

const _widths = [320.0, 360.0], _scales = [1.0, 1.5, 2.0];

/// On purpose.
const intended = [
  Allowed(
    '_ReminderTile',
    {Fault.cut},
    'the note of a reminder is a two-line preview; a tap opens all of it',
  ),
  Allowed(
    null,
    {Fault.brokenWord},
    'an email address has no space to wrap at',
    texts: {'@'},
  ),
  Allowed('_NavItem', {
    Fault.shrunk,
  }, 'four labels share the width of the phone: they grow up to x1.3'),
  Allowed('AppBar', {
    Fault.shrunk,
  }, 'Flutter lets the title of an app bar grow up to x1.34'),
  Allowed('InputDecorator', {
    Fault.shrunk,
  }, 'the label of a filled field moves up and gets smaller'),
  Allowed('_Applicator', {
    Fault.shrunk,
  }, 'the words on the drawing of the sensor are part of it'),
  Allowed('_WeightDial', {
    Fault.apart,
  }, 'a big number has its unit under it; both are whole'),
];

// ---- Made-up data -------------------------------------------------------------------

class _Caregiver extends CaregiverAssignment {
  _Caregiver(this.email);
  @override
  final String? email;
  @override
  String? get status => email == null ? null : 'pending';
}

class _Connection implements DoctorConnectionApi {
  _Connection(this.connection);
  final DoctorConnection connection;
  @override
  Future<DoctorConnection> current() async => connection;
}

class _Reports implements HealthReportsApi {
  @override
  Future<List<HealthReport>> reports() async => [
    HealthReport(
      id: 'a',
      firstDay: DateTime(2026, 12, 8),
      lastDay: DateTime(2026, 12, 21),
      generatedAt: DateTime(2026, 12, 22, 9, 30),
      sentToDoctor: true,
    ),
    HealthReport(
      id: 'b',
      firstDay: DateTime(2026, 11, 24),
      lastDay: DateTime(2026, 12, 7),
      generatedAt: DateTime(2026, 12, 8, 9, 30),
      test: true,
    ),
  ];
  @override
  Future<Uint8List> pdf(String id, {String lang = 'en'}) async => Uint8List(4);
}

/// The scale has measured a weight that is not saved yet.
class _Steady extends ScaleSession {
  _Steady() : super(FakeScaleScanner());
  @override
  ScaleStatus get status => ScaleStatus.stabilized;
  @override
  ScalePhase get phase => ScalePhase.steady;
  @override
  double? get kg => 156.35;
}

const _largeGlucose = [118.0, 256.0, 600.0];

final _meal = MealEntry(
  type: MealType.breakfast,
  photo: base64Decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAA'
    'AABJRU5ErkJggg==',
  ),
  analysis: const MealAnalysis(
    isDemo: true,
    foods: [
      FoodItem(
        'Grilled chicken',
        grams: 120,
        carbs: 0,
        calories: 198,
        confidence: .94,
      ),
    ],
    carbs: 138,
    calories: 1418,
    protein: 42,
    fat: 11,
    fiber: 7,
    accuracy: .88,
  ),
);

class _World {
  _World(String lang, _Screen screen) {
    final demo = demoRepositories();
    repos = Repositories(
      reminders: demo.reminders,
      glucose: demo.glucose,
      alerts: demo.alerts,
      doctorChat: demo.doctorChat,
      prescriptions: demo.prescriptions,
      doses: demo.doses,
      weights: demo.weights,
      healthReports: _Reports(),
      doctorConnection: _Connection(
        screen.linked ? DoctorConnection.linked : DoctorConnection.none,
      ),
    );
    inbox = AlertInbox(repos.alerts);
    reminders = ReminderList(repos.reminders, NoopReminderScheduler());
    caregiver = _Caregiver(screen.caregiver);
    settings.locale = Locale(lang);
    auth
      ..status = screen.signedOut ? AuthStatus.signedOut : AuthStatus.signedIn
      ..user = AppUser(
        id: 'u',
        role: 'patient',
        email: 'patient.name@example.com',
        fullName: lang == 'ar' ? 'محمد عبد الرحمن' : 'Alexander Thompson',
        dateOfBirth: DateTime(1990, 9, 23),
        diabetesType: 'type2',
        phone: '+20 100 000 0000',
      );
    if (screen.paired) {
      final now = DateTime.now();
      sensor
        ..pair('1234')
        ..addLocal(
          DateTime(now.year, now.month, now.day),
          screen.large ? 600 : 256,
        );
    }
    if (screen.meal) meals.add(_meal);
    large = screen.large;
  }

  final settings = AppSettings(), sensor = SensorSession(), meals = MealLog();
  final trend = GlucoseTrendData(), weights = WeightData();
  final auth = AuthSession();
  late final Repositories repos;
  late final bool large;
  late final AlertInbox inbox;
  late final ReminderList reminders;
  late final CaregiverAssignment caregiver;

  Future<void> load() async {
    final now = DateTime.now();
    if (large) {
      // typed in, so each row has a delete button too
      await repos.glucose.add([
        for (final (i, value) in _largeGlucose.indexed)
          GlucoseReading(
            id: '',
            value: value,
            at: now.subtract(Duration(minutes: 20 + i)),
            source: 'manual',
          ),
      ]);
      await repos.weights.add(
        WeightReading(
          id: '',
          kg: 156.35,
          at: now.subtract(const Duration(hours: 1)),
          source: kWeightSourceScale,
          heightCm: 187.5,
          steady: true,
        ),
      );
    }
    for (final (kg, ago) in [
      (71.35, const Duration(days: 2)),
      (70.9, const Duration(minutes: 5)),
    ]) {
      await repos.weights.add(
        WeightReading(
          id: '',
          kg: kg,
          at: now.subtract(ago),
          source: kWeightSourceManual,
          heightCm: 161,
        ),
      );
    }
    await trend.load(repos.glucose);
    await weights.load(repos.weights);
    await inbox.refresh();
    await reminders.load();
  }

  Widget app(Widget home, double scale) {
    final base = buildTheme(Brightness.light);
    Widget app = MaterialApp(
      theme: base.copyWith(
        textTheme: base.textTheme.apply(
          fontFamily: 'Roboto',
          fontFamilyFallback: [kArabicFallback],
        ),
      ),
      locale: settings.locale,
      supportedLocales: L10n.supported,
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(
          textScaler: TextScaler.linear(scale),
          disableAnimations: true,
        ),
        child: child!,
      ),
      home: home,
    );
    app = AppScope<AppSettings>(notifier: settings, child: app);
    app = AppScope<SensorSession>(notifier: sensor, child: app);
    app = AppScope<GlucoseTrendData>(notifier: trend, child: app);
    app = AppScope<WeightData>(notifier: weights, child: app);
    app = AppScope<MealLog>(notifier: meals, child: app);
    app = AppScope<AuthSession>(notifier: auth, child: app);
    app = AppScope<AlertInbox>(notifier: inbox, child: app);
    app = AppScope<ReminderList>(notifier: reminders, child: app);
    app = AppScope<CaregiverAssignment>(notifier: caregiver, child: app);
    return RepositoryScope(repos: repos, child: app);
  }

  void dispose() {
    for (final n in [
      settings,
      sensor,
      meals,
      trend,
      weights,
      auth,
      inbox,
      reminders,
      caregiver,
    ]) {
      n.dispose();
    }
  }
}

// ---- Screens ------------------------------------------------------------------------

typedef _Steps = Future<void> Function(WidgetTester t);

class _Screen {
  const _Screen(
    this.name,
    this.shows, {
    this.home = AppShell.new,
    this.steps,
    this.paired = false,
    this.meal = false,
    this.large = false,
    this.linked = true,
    this.signedOut = false,
    this.phone = false,
    this.caregiver,
    this.languages = const {'en', 'ar'},
  });
  final String name;

  /// A widget that is only on this screen: [_open] fails when it is not there.
  final Type shows;
  final Widget Function() home;
  final _Steps? steps;
  final bool paired, linked, signedOut;

  /// With one analyzed meal; with [_largeGlucose] and a weight of 156.35 kg.
  final bool meal, large;

  /// As high as a phone, not as high as its content: for a dialog.
  final bool phone;

  final String? caregiver;

  /// The languages with words long enough to need the large-text layout on this screen.
  final Set<String> languages;
}

/// A private widget of the app.
Finder _named(String type) =>
    find.byWidgetPredicate((w) => '${w.runtimeType}' == type);

Future<void> _settle(WidgetTester t) async {
  for (var i = 0; i < 3; i++) {
    await t.pump(const Duration(milliseconds: 350));
  }
}

_Steps _tab(int i) => (t) async {
  await t.tap(find.byKey(ValueKey('nav-$i')));
  await _settle(t);
};

/// Opens a row of the Profile tab, then taps [icon] if there is one.
_Steps _profile(String key, {IconData? icon}) => (t) async {
  await _tab(3)(t);
  final title = L10n.of(t.element(find.byType(Scaffold).first), key);
  await t.tap(find.text(title).last);
  await _settle(t);
  if (icon != null) {
    await t.tap(find.byIcon(icon).first);
    await _settle(t);
  }
};

final _largeScreens = [
  _Screen(
    'All readings, large',
    GlucoseHistoryScreen,
    large: true,
    steps: _profile('all_readings'),
  ),
  _Screen(
    'Weight history, large',
    WeightHistoryScreen,
    large: true,
    steps: _profile('weight_history'),
  ),
  _Screen(
    'Summary, large',
    SummaryScreen,
    paired: true,
    large: true,
    steps: _tab(1),
  ),
];

final _weighing = _Screen(
  'Weigh-in, steady',
  ScaleScreen,
  home: () => ScaleScreen(session: _Steady()),
);

/// Types a glucose value on the Sensor tab.
Future<void> _manual(WidgetTester t) async {
  await t.tap(find.byKey(const ValueKey('record-mode-1')));
  await _settle(t);
  await t.enterText(find.byKey(const ValueKey('manual-value')), '256');
  await _settle(t);
}

final _screens = [
  const _Screen('Sensor, paired', SensorScreen, paired: true),
  _Screen('Summary, no sensor', SummaryScreen, steps: _tab(1)),
  _Screen('Summary, paired', SummaryScreen, paired: true, steps: _tab(1)),
  _Screen('Meals', MealsScreen, steps: _tab(2)),
  _Screen('Meals with a meal', MealsScreen, meal: true, steps: _tab(2)),
  _Screen(
    'Meal details',
    AnalysisView,
    meal: true,
    steps: (t) async {
      await _tab(2)(t);
      // the card, not its text: the middle of a long line can be outside the card
      await t.tap(
        find.ancestor(
          of: find.textContaining('Grilled chicken'),
          matching: find.byType(InkWell),
        ),
      );
      await _settle(t);
    },
  ),
  ..._largeScreens,
  _Screen('Profile', ProfileScreen, steps: _tab(3)),
  _Screen(
    'All readings',
    GlucoseHistoryScreen,
    languages: const {'en'},
    steps: _profile('all_readings'),
  ),
  _Screen(
    'Weight history',
    WeightHistoryScreen,
    languages: const {'en'},
    steps: _profile('weight_history'),
  ),
  _Screen(
    'Health reports',
    HealthReportsScreen,
    steps: _profile('reports_title'),
  ),
  _Screen(
    'One report',
    ReportViewerScreen,
    home: () => HealthReportsScreen(
      api: _Reports(),
      viewBuilder: (_, _) => const SizedBox.expand(),
    ),
    steps: (t) async {
      await t.tap(find.byKey(const ValueKey('open-a')));
      await _settle(t);
    },
  ),
  _Screen(
    'Notifications',
    NotificationsScreen,
    steps: _profile('alerts_title'),
  ),
  _Screen('Reminders', RemindersScreen, steps: _profile('reminders_title')),
  _Screen(
    'Add reminder',
    ReminderEditor,
    steps: _profile('reminders_title', icon: Icons.add_rounded),
  ),
  _Screen(
    'Doctor link, not linked',
    DoctorLinkScreen,
    languages: const {'en'},
    linked: false,
    steps: _profile('link_doctor_title'),
  ),
  _Screen(
    'Caregiver, none',
    CaregiverScreen,
    languages: const {'ar'},
    steps: _profile('caregiver_title'),
  ),
  _Screen(
    'Caregiver, waiting',
    CaregiverScreen,
    languages: const {'en'},
    caregiver: 'caregiver.name@example.com',
    steps: _profile('caregiver_title'),
  ),
  _Screen(
    'Weigh-in',
    ScaleScreen,
    languages: const {'en'},
    home: () => ScaleScreen(session: ScaleSession(FakeScaleScanner())),
  ),
  _Screen(
    'Sign up',
    SignUpScreen,
    languages: const {'en'},
    home: SignUpScreen.new,
    signedOut: true,
  ),
  _Screen(
    'Forgot password',
    ForgotPasswordScreen,
    home: ForgotPasswordScreen.new,
    signedOut: true,
  ),
  _Screen('Sign in', LoginScreen, home: LoginScreen.new, signedOut: true),
  const _Screen('Sensor, not paired', SensorScreen),
  _Screen('Sensor, manual', ManualReadingCard, steps: _manual),
  _Screen(
    'Personal information',
    LabelledDropdown,
    steps: _profile('personal_info'),
  ),
  _Screen('Help & support', HelpScreen, steps: _profile('help')),
  _Screen(
    'Change password',
    ChangePasswordScreen,
    steps: _profile('change_password'),
  ),
  _Screen(
    'Medications',
    MyMedicationsScreen,
    languages: const {'en'},
    steps: _profile('meds_title'),
  ),
  _Screen(
    'Add reading',
    TextFormField,
    steps: _profile('all_readings', icon: Icons.add_rounded),
  ),
  _Screen(
    'Delete reading',
    AlertDialog,
    large: true,
    phone: true,
    steps: _profile('all_readings', icon: Icons.delete_outline_rounded),
  ),
  _Screen(
    'Enter weight',
    ManualWeightSheet,
    steps: _profile('weight_history', icon: Icons.add_rounded),
  ),
  _weighing,
];

/// Opens [screen] in [lang], runs [check], and closes it again.
Future<void> _open(
  WidgetTester t,
  _Screen screen,
  String lang,
  double width,
  double scale,
  void Function() check,
) async {
  t.view.devicePixelRatio = 1;
  t.view.physicalSize = Size(width, 9000); // the whole page at once
  final world = _World(lang, screen);
  // an overflow is reported by the check, with its widget; any other error still fails the test
  final onError = FlutterError.onError;
  FlutterError.onError = (d) {
    if (!d.exceptionAsString().contains('A RenderFlex overflowed')) {
      onError?.call(d);
    }
  };
  try {
    await world.load();
    await t.pumpWidget(world.app(screen.home(), scale));
    await _settle(t);
    await screen.steps?.call(t);
    if (screen.phone) {
      t.view.physicalSize = Size(width, 780);
      await _settle(t);
    }
  } finally {
    FlutterError.onError = onError;
  }
  final target = find.byType(screen.shows);
  expect(
    target,
    screen.shows == TextFormField ? findsWidgets : findsOneWidget,
    reason: '${screen.name} did not open',
  );
  expect(
    ModalRoute.of(t.element(target.first))?.isCurrent,
    isTrue,
    reason: '${screen.name} is covered by another screen',
  );
  check();
  await t.pumpWidget(const SizedBox());
  await t.pump(const Duration(seconds: 1));
  world.dispose();
}

/// One test per screen, with every width and text size, and tests for the values and the
/// measurement picker, in [lang].
void layoutTests(String lang) {
  setUpAll(() => loadLayoutFonts(lang));
  // a tap that misses its widget is an error, not a warning
  setUp(() => WidgetController.hitTestWarningShouldBeFatal = true);
  tearDown(() => WidgetController.hitTestWarningShouldBeFatal = false);

  for (final screen in _screens.where((s) => s.languages.contains(lang))) {
    testWidgets('${screen.name} is readable at large text ($lang)', (t) async {
      addTearDown(t.view.reset);
      final found = <String>[];
      for (final width in _widths) {
        for (final scale in _scales) {
          await _open(t, screen, lang, width, scale, () {
            for (final p in layoutProblems()) {
              if (intended.any((a) => a.covers(p))) continue;
              found.add(
                '${width.round()} dp, text x$scale: "${p.text}" in ${p.widget} '
                '${p.fault.says} (${p.size})',
              );
            }
          });
        }
      }
      expect(found, isEmpty, reason: found.join('\n'));
    });
  }

  for (final screen in _largeScreens) {
    testWidgets('${screen.name}: no value is split ($lang)', (t) async {
      addTearDown(t.view.reset);
      await _open(t, screen, lang, 320, 2, () {
        final values = measuredValues();
        final expected = switch (screen.name) {
          'All readings, large' => {'118', '256', '600'},
          'Weight history, large' => {'156.35'},
          _ => {'600'},
        };
        expect({for (final v in values) v.value}, containsAll(expected));
        expect([
          for (final v in values)
            if (!v.whole) v.value,
        ], isEmpty);
      });
    });
  }

  testWidgets('the weight on the dial is whole and inside the ring ($lang)', (
    t,
  ) async {
    addTearDown(t.view.reset);
    for (final width in _widths) {
      for (final scale in _scales) {
        await _open(t, _weighing, lang, width, scale, () {
          final where = '${width.round()} dp, text x$scale';
          expect(measuredValues(), [
            (value: '156.35', whole: true),
          ], reason: where);
          final text = t.getRect(find.byKey(const ValueKey('scale-kg')));
          final dial = t.getRect(_named('_WeightDial'));
          expect(text.left, greaterThan(dial.left + 8), reason: where);
          expect(text.right, lessThan(dial.right - 8), reason: where);
        });
      }
    }
  });

  testWidgets('a typed glucose value is whole ($lang)', (t) async {
    addTearDown(t.view.reset);
    final manual = _screens.firstWhere((s) => s.name == 'Sensor, manual');
    for (final width in _widths) {
      for (final scale in _scales) {
        await _open(t, manual, lang, width, scale, () {
          final field = t.state<EditableTextState>(find.byType(EditableText));
          expect(
            field.renderEditable.maxScrollExtent,
            0,
            reason: '${width.round()} dp, text x$scale',
          );
        });
      }
    }
  });

  testWidgets('the words on the sensor drawing stay inside it ($lang)', (
    t,
  ) async {
    addTearDown(t.view.reset);
    final sensor = _screens.firstWhere((s) => s.name == 'Sensor, not paired');
    for (final width in _widths) {
      for (final scale in _scales) {
        await _open(t, sensor, lang, width, scale, () {
          final where = '${width.round()} dp, text x$scale';
          final device = t.getRect(_named('_Applicator'));
          for (final word in ['Dexcom', 'G7']) {
            final text = t.getRect(find.text(word));
            expect(text.left, greaterThan(device.left + 4), reason: where);
            expect(text.right, lessThan(device.right - 4), reason: where);
          }
        });
      }
    }
  });

  testWidgets('the delete question can be read to its end and answered ($lang)', (
    t,
  ) async {
    addTearDown(t.view.reset);
    final question = _screens.firstWhere((s) => s.name == 'Delete reading');
    for (final width in _widths) {
      for (final scale in _scales) {
        await _open(t, question, lang, width, scale, () {
          final where = '${width.round()} dp, text x$scale';
          Finder inside(Finder f) =>
              find.descendant(of: find.byType(AlertDialog), matching: f);
          final body = inside(
            find.textContaining(
              lang == 'ar'
                  ? 'لكن ربما يكون قد اطّلع عليه.'
                  : 'but they may have already seen it.',
            ),
          );
          expect(body, findsOneWidget, reason: where);
          final buttons = inside(find.byType(TextButton));
          expect(buttons.hitTestable(), findsNWidgets(2), reason: where);
          // where the text ends once the question is scrolled down
          final scroll = t.state<ScrollableState>(inside(find.byType(Scrollable)));
          final end = t.getRect(body).bottom - scroll.position.maxScrollExtent;
          for (final button in buttons.evaluate()) {
            final top = t.getRect(find.byWidget(button.widget)).top;
            expect(end, lessThanOrEqualTo(top), reason: where);
          }
        });
      }
    }
  });

  testWidgets('every measurement can be read and picked ($lang)', (t) async {
    addTearDown(t.view.reset);
    final summary = _screens.firstWhere((s) => s.name == 'Summary, no sensor');
    for (final width in _widths) {
      for (final scale in [1.5, 2.0]) {
        await _open(t, summary, lang, width, scale, () {
          for (final m in HealthMetric.values) {
            final chip = t.getRect(find.byKey(ValueKey('metric-${m.name}')));
            final where = '${m.name}, ${width.round()} dp, text x$scale';
            expect(chip.left, greaterThanOrEqualTo(0), reason: where);
            expect(chip.right, lessThanOrEqualTo(width), reason: where);
          }
        });
      }
    }
  });

  if (lang != 'ar') return;

  testWidgets('all readings of a day have the same layout (ar)', (t) async {
    addTearDown(t.view.reset);
    final readings = _screens.firstWhere(
      (s) => s.name == 'All readings, large',
    );
    for (final width in _widths) {
      for (final scale in [1.0, 1.3, 1.5, 1.6, 2.0]) {
        await _open(t, readings, lang, width, scale, () {
          for (final day in find.byType(SettingsGroup).evaluate()) {
            final rows = find.descendant(
              of: find.byWidget(day.widget),
              matching: find.byType(HistoryRow),
            );
            // the details are under the value, or beside the icon like the value
            final stacked = {
              for (final row in rows.evaluate())
                t
                        .getRect(
                          find
                              .descendant(
                                of: find.byWidget(row.widget),
                                matching: find.text(
                                  (row.widget as HistoryRow).detail,
                                ),
                              )
                              .first,
                        )
                        .right >
                    t.getRect(find.byWidget(row.widget)).right - 40,
            };
            expect(
              stacked,
              hasLength(1),
              reason: '${width.round()} dp, text x$scale',
            );
          }
        });
      }
    }
  });

  testWidgets('the sign of a weight change is before the number (ar)', (
    t,
  ) async {
    addTearDown(t.view.reset);
    await _open(t, _screens[1], lang, 360, 1, () {
      final change = find.byElementPredicate(
        (e) =>
            e.widget is RichText &&
            (e.widget as RichText).text.toPlainText().contains('−0.45'),
      );
      final p = change.evaluate().single.renderObject! as RenderParagraph;
      final start = p.text.toPlainText().indexOf('−');
      double left(int i) => p
          .getBoxesForSelection(
            TextSelection(baseOffset: i, extentOffset: i + 1),
          )
          .single
          .left;
      expect(left(start), lessThan(left(start + 1)));
    });
  });
}
