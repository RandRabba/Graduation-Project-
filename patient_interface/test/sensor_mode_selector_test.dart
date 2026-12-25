// The Sensor / Manual cards at the top of the Sensor tab: every word shows in full, on small
// phones and with a large system text size.
//
// Latin text is measured with Roboto, from the Flutter SDK. The SDK has no Arabic font, so Arabic
// letters are placeholder boxes with other widths than on a phone: these tests show that Arabic
// wraps or stacks instead of being cut, not how it looks or where it starts to stack.
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/app_state.dart';
import 'package:patient_interface/manual_reading.dart';
import 'package:patient_interface/sensor_screen.dart';
import 'package:patient_interface/theme.dart';

const _texts = {
  'en': ['Sensor', 'From your sensor', 'Manual', 'Type it in'],
  'ar': ['المستشعر', 'من مستشعرك', 'يدوي', 'أدخلها بنفسك'],
};

final _sensor = find.byKey(const ValueKey('record-mode-0'));
final _manual = find.byKey(const ValueKey('record-mode-1'));

Future<void> _loadRoboto() async {
  final dir =
      '${Platform.environment['FLUTTER_ROOT']}/bin/cache/artifacts/material_fonts';
  final loader = FontLoader('Roboto');
  for (final f in ['regular', 'medium', 'bold']) {
    final bytes = File('$dir/Roboto-$f.ttf').readAsBytesSync();
    loader.addFont(Future.value(ByteData.sublistView(bytes)));
  }
  await loader.load();
}

/// Opens the Sensor tab. Returns the layout errors of the whole screen: other parts of it
/// overflow at large text sizes, so each test looks only for the ones of the selector.
Future<List<String>> _open(
  WidgetTester tester, {
  String lang = 'en',
  double width = 360,
  double scale = 1,
  Brightness brightness = Brightness.light,
}) async {
  tester.view.physicalSize = Size(width, 4400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final session = SensorSession();
  addTearDown(session.dispose);
  final theme = buildTheme(brightness);
  final errors = <String>[];
  final report = FlutterError.onError;
  FlutterError.onError = (d) => errors.add(d.toString());
  try {
    await tester.pumpWidget(
      MaterialApp(
        theme: theme.copyWith(
          textTheme: theme.textTheme.apply(fontFamily: 'Roboto'),
        ),
        locale: Locale(lang),
        supportedLocales: const [Locale('en'), Locale('ar')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(
            textScaler: TextScaler.linear(scale),
            disableAnimations: true, // the picture floats for ever otherwise
          ),
          child: child!,
        ),
        home: AppScope<SensorSession>(
          notifier: session,
          child: Scaffold(body: SensorScreen(onNavigate: (_) {})),
        ),
      ),
    );
    await tester.pumpAndSettle();
  } finally {
    FlutterError.onError = report;
  }
  return errors;
}

/// [text] inside one of the two cards ("Sensor" is also the title of the page).
Finder _inCard(String text) => find.descendant(
  of: find.byWidgetPredicate(
    (w) =>
        w.key == const ValueKey('record-mode-0') ||
        w.key == const ValueKey('record-mode-1'),
  ),
  matching: find.text(text),
);

RenderParagraph _paragraph(WidgetTester tester, String text) =>
    tester.renderObject<RenderParagraph>(
      find.descendant(of: _inCard(text), matching: find.byType(RichText)),
    );

/// Every row and column of the selector.
Iterable<RenderObject> _flexes() => {
  for (final card in [_sensor, _manual]) ...[
    ...find.descendant(of: card, matching: find.bySubtype<Flex>()).evaluate(),
    ...find.ancestor(of: card, matching: find.bySubtype<Flex>()).evaluate(),
  ],
}.map((e) => e.renderObject!);

void main() {
  setUpAll(_loadRoboto);

  for (final lang in ['en', 'ar']) {
    for (final width in [320.0, 360.0, 412.0]) {
      for (final scale in [1.0, 1.3, 1.5, 2.0]) {
        testWidgets('$lang, ${width.round()} dp, text x$scale: every word shows', (
          tester,
        ) async {
          final errors = await _open(
            tester,
            lang: lang,
            width: width,
            scale: scale,
          );
          for (final text in _texts[lang]!) {
            expect(_inCard(text), findsOneWidget, reason: text);
            final p = _paragraph(tester, text);
            expect(p.didExceedMaxLines, isFalse, reason: '$text is cut');
            expect(
              p.getMinIntrinsicWidth(double.infinity),
              lessThanOrEqualTo(p.size.width),
              reason: 'a word of "$text" is broken in the middle',
            );
          }
          for (final flex in _flexes()) {
            expect(
              errors.where((e) => e.contains(describeIdentity(flex))),
              isEmpty,
            );
          }
        });
      }
    }
  }

  testWidgets('side by side with the same height at the normal text size', (
    tester,
  ) async {
    await _open(tester);
    final a = tester.getRect(_sensor), b = tester.getRect(_manual);
    expect(a.top, b.top);
    expect(a.height, b.height);
    expect(a.width, b.width);
    expect(a.right, lessThan(b.left));
    // the sensor text takes more lines than the manual one, so the heights were made equal
    expect(
      _paragraph(tester, 'From your sensor').size.height,
      greaterThan(_paragraph(tester, 'Type it in').size.height),
    );
  });

  testWidgets('one under the other, full width, at a large text size', (
    tester,
  ) async {
    await _open(tester, scale: 2);
    final a = tester.getRect(_sensor), b = tester.getRect(_manual);
    expect(a.bottom, lessThan(b.top));
    expect(a.left, b.left);
    expect(a.width, 320); // 360 less the page padding
    expect(b.width, 320);
  });

  testWidgets('Manual shows the entry card, Sensor goes back', (tester) async {
    await _open(tester);
    expect(find.byType(ManualReadingCard), findsNothing);
    await tester.tap(_manual);
    await tester.pumpAndSettle();
    expect(find.byType(ManualReadingCard), findsOneWidget);
    await tester.tap(_sensor);
    await tester.pumpAndSettle();
    expect(find.byType(ManualReadingCard), findsNothing);
  });

  for (final brightness in Brightness.values) {
    testWidgets('the selected subtitle has the full colour (${brightness.name})', (
      tester,
    ) async {
      await _open(tester, brightness: brightness);
      final p = brightness == Brightness.dark
          ? AppPalette.dark
          : AppPalette.light;
      Color? color(String text) => _paragraph(tester, text).text.style!.color;
      expect(color('From your sensor'), p.onPrimary);
      expect(color('Type it in'), p.muted);
      await tester.tap(_manual);
      await tester.pumpAndSettle();
      expect(color('From your sensor'), p.muted);
      expect(color('Type it in'), p.onPrimary);
    });
  }
}
