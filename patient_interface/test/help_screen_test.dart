// Profile > Help & support: it opens, names the app's real buttons and pages, and makes no claims.
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/app_state.dart';
import 'package:patient_interface/auth.dart';
import 'package:patient_interface/common.dart';
import 'package:patient_interface/demo_data.dart';
import 'package:patient_interface/help_screen.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/profile_screen.dart';
import 'package:patient_interface/theme.dart';

Widget _app(
  Widget home, {
  String lang = 'en',
  Brightness brightness = Brightness.light,
}) => MaterialApp(
  theme: buildTheme(brightness),
  locale: Locale(lang),
  supportedLocales: L10n.supported,
  localizationsDelegates: GlobalMaterialLocalizations.delegates,
  home: home,
);

/// Every text of the help page, with the keys of the labels it quotes, in order.
const _texts = <String, List<String>>{
  'help_emergency_title': [],
  'help_emergency_body': [],
  'help_start_title': [],
  'help_start_body': [],
  'help_start_sensor': ['tab_sensor'],
  'help_start_summary': ['tab_summary'],
  'help_start_meals': ['tab_meals'],
  'help_start_profile': ['tab_profile'],
  'help_reading_title': [],
  'help_reading_1': ['tab_sensor', 'mode_manual'],
  'help_reading_2': [],
  'help_reading_3': ['save_reading'],
  'help_reading_earlier': ['all_readings', 'save'],
  'help_reminders_title': [],
  'help_reminders_1': ['reminders_title'],
  'help_reminders_2': [],
  'help_reminders_3': ['save'],
  'help_reminders_delete': ['edit_reminder', 'delete_reminder'],
  'help_notifications': ['alerts_title'],
  'help_doctor_title': [],
  'help_doctor_1': [],
  'help_doctor_2': ['link_doctor_title'],
  'help_doctor_3': ['link_doctor_button'],
  'help_doctor_linked': [],
  'help_doctor_chat': ['chat_doctor'],
  'help_about_title': [],
  'help_about_body': [],
};

/// The texts that say where a page is: "Profile > ...".
const _paths = {
  'help_reading_earlier',
  'help_reminders_1',
  'help_notifications',
  'help_doctor_2',
  'help_doctor_chat',
};

/// Shows the page with no repositories around it, so a data call would fail, and all of it at once.
Future<BuildContext> _show(
  WidgetTester t,
  String lang, [
  Brightness brightness = Brightness.light,
]) async {
  t.view.devicePixelRatio = 1;
  t.view.physicalSize = const Size(400, 9000);
  addTearDown(t.view.reset);
  await t.pumpWidget(
    _app(const HelpScreen(), lang: lang, brightness: brightness),
  );
  return t.element(find.byType(HelpScreen));
}

List<String> _shown(WidgetTester t) => [
  for (final w in t.widgetList<Text>(find.byType(Text))) ?w.data,
];

void main() {
  testWidgets('the Profile row opens the page: no badge, no toast', (t) async {
    t.view.devicePixelRatio = 1;
    t.view.physicalSize = const Size(400, 3000);
    addTearDown(t.view.reset);
    final settings = AppSettings(), sensor = SensorSession();
    final auth = AuthSession(), inbox = AlertInbox(demoRepositories().alerts);
    for (final n in <ChangeNotifier>[settings, sensor, auth, inbox]) {
      addTearDown(n.dispose);
    }
    Widget app = _app(Scaffold(body: ProfileScreen(onNavigate: (_) {})));
    app = AppScope<AppSettings>(notifier: settings, child: app);
    app = AppScope<SensorSession>(notifier: sensor, child: app);
    app = AppScope<AuthSession>(notifier: auth, child: app);
    app = AppScope<AlertInbox>(notifier: inbox, child: app);
    await t.pumpWidget(app);

    expect(find.byType(SoonTag), findsNothing);
    await t.tap(find.text('Help & support'));
    await t.pumpAndSettle();
    expect(find.byType(HelpScreen), findsOneWidget);
    expect(find.byType(SnackBar), findsNothing);

    await t.pageBack();
    await t.pumpAndSettle();
    expect(find.byType(HelpScreen), findsNothing);
    expect(find.byType(ProfileScreen), findsOneWidget);
  });

  for (final lang in ['en', 'ar']) {
    testWidgets('all the texts are on the page, the emergency first ($lang)', (
      t,
    ) async {
      final context = await _show(t, lang);
      final shown = _shown(t);
      for (final key in _texts.keys) {
        expect(shown, contains(context.tr(key)), reason: key);
      }
      // the topics from top to bottom
      final tops = [
        for (final key in _texts.keys)
          if (key.endsWith('_title'))
            t.getTopLeft(find.text(context.tr(key))).dy,
      ];
      expect(tops, [...tops]..sort());
      // nothing else, except the title, the step numbers and the bullets
      final known = {
        context.tr('help'),
        for (final key in _texts.keys) context.tr(key),
      };
      final rest = shown.where((s) => !known.contains(s)).toSet();
      expect(rest, {'•', '1.', '2.', '3.'});
      // a key missing in Arabic would show the English text
      if (lang == 'ar') {
        for (final key in _texts.keys) {
          expect(context.tr(key), matches(RegExp('[\u0600-\u06ff]')));
        }
      }
    });

    testWidgets('every quoted name is the real one in the app ($lang)', (
      t,
    ) async {
      final context = await _show(t, lang);
      final quotes = RegExp('[“«]([^”»]+)[”»]');
      _texts.forEach((key, labels) {
        final text = context.tr(key);
        expect(
          [for (final m in quotes.allMatches(text)) m[1]],
          [for (final label in labels) context.tr(label)],
          reason: key,
        );
        final path = '${context.tr('tab_profile')} ${lang == 'ar' ? '←' : '>'}';
        expect(text.contains(path), _paths.contains(key), reason: key);
      });
    });

    testWidgets('a "+" stays on the line of the word before it ($lang)', (
      t,
    ) async {
      final context = await _show(t, lang);
      for (final key in ['help_reading_earlier', 'help_reminders_1']) {
        final text = context.tr(key), plus = text.indexOf('+');
        expect(plus, greaterThan(0), reason: key);
        expect(text[plus - 1], '\u00a0', reason: key);
      }
    });

    testWidgets('no numbers, contact details or sensor claims ($lang)', (
      t,
    ) async {
      final context = await _show(t, lang);
      for (final key in _texts.keys) {
        final text = context.tr(key);
        // no digit at all: no glucose value or range, no phone number
        expect(text, isNot(matches(RegExp('[0-9٠-٩۰-۹]'))), reason: key);
        expect(
          text.toLowerCase(),
          isNot(
            matches(
              RegExp(r'@|https?:|www\.|\.(com|org|net)\b|mg/dl|dexcom|accura|دقة'),
            ),
          ),
          reason: key,
        );
      }
    });
  }

  for (final brightness in Brightness.values) {
    testWidgets('is built with the ${brightness.name} theme', (t) async {
      final context = await _show(t, 'en', brightness);
      expect(t.takeException(), isNull);
      final p = brightness == Brightness.dark
          ? AppPalette.dark
          : AppPalette.light;
      final body = t.widget<Text>(
        find.text(context.tr('help_emergency_body')),
      );
      expect(body.style!.color, p.ink);
    });
  }
}
