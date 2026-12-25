// Checks that a screen stays readable at large system text sizes: no text is cut, no word is broken
// in the middle, no number is apart from its unit, no text is taller than its box, no text is drawn
// smaller than the phone asks for, and nothing overflows. Every problem names the text and the widget
// it is in. Used by layout_en_test.dart and layout_ar_test.dart.
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/theme.dart' show kSystemFont;

// ---- Real fonts ---------------------------------------------------------------------

/// The family that draws Arabic letters under Roboto, as the phone's own fallback font does.
const kArabicFallback = 'Arabic fallback';

/// Loads the fonts the text is measured with: flutter_test's own font draws every letter as a
/// square, which is much wider than on a phone. Roboto and the icons come with the Flutter SDK,
/// IBM Plex Sans Arabic with the backend's PDF reports. The test FAILS when a file is missing.
///
/// The app names no font on its buttons and app bars ([kSystemFont]); that family can only be one
/// font per test process, so each language has its own test file.
Future<void> loadLayoutFonts(String lang) async {
  // .../bin/cache/artifacts/engine/<platform>/flutter_tester
  final sdk = File(
    Platform.resolvedExecutable,
  ).parent.parent.parent.uri.resolve('material_fonts/').toFilePath();
  const plex = '../backend/app/reports/fonts/IBMPlexSansArabic';
  final roboto = [
    for (final w in ['regular', 'medium', 'bold']) '${sdk}roboto-$w.ttf',
  ];
  const arabic = ['$plex-Regular.ttf', '$plex-Bold.ttf'];
  await _load('Roboto', roboto);
  await _load(kArabicFallback, arabic);
  await _load(kSystemFont, lang == 'ar' ? arabic : roboto);
  await _load('MaterialIcons', ['${sdk}materialicons-regular.otf']);
}

Future<void> _load(String family, List<String> files) async {
  final loader = FontLoader(family);
  for (final path in files) {
    final file = File(path);
    if (!file.existsSync()) {
      fail(
        'The layout tests need the font file ${file.absolute.path}, which is missing. Roboto comes '
        'with the Flutter SDK (run "flutter precache"); IBM Plex Sans Arabic is in '
        'backend/app/reports/fonts. Run the tests from the patient_interface folder.',
      );
    }
    loader.addFont(Future.value(ByteData.sublistView(file.readAsBytesSync())));
  }
  await loader.load();
}

// ---- The check ----------------------------------------------------------------------

enum Fault {
  cut('is cut'),
  brokenWord('has a word broken in the middle'),
  tooTall('is taller than its box'),
  shrunk('is drawn smaller than asked'),
  apart('has a number apart from its unit'),
  overflow('overflows');

  const Fault(this.says);
  final String says;
}

typedef Problem = ({Fault fault, String widget, String text, String size});

/// A problem that is accepted, with the reason: [widget] is the innermost widget (null: any), and
/// when [texts] are given, one of them must be in the text.
class Allowed {
  const Allowed(this.widget, this.faults, this.reason, {this.texts});
  final String? widget;
  final String reason;
  final Set<Fault> faults;
  final Set<String>? texts;

  bool covers(Problem p) =>
      (widget == null || p.widget.split(' < ').first == widget) &&
      faults.contains(p.fault) &&
      (texts == null || texts!.any(p.text.contains));
}

/// The app's own widgets, read from the source, plus the Flutter ones worth naming.
final Set<String> _named = {
  for (final f in Directory('lib').listSync().whereType<File>())
    for (final m in RegExp(
      r'^class (\w+) extends (?:Stateless|Stateful)Widget',
      multiLine: true,
    ).allMatches(f.readAsStringSync()))
      m[1]!,
  ...['AppBar', 'AlertDialog', 'InputDecorator', 'ChoiceChip', 'ListTile'],
}..remove('AppCard'); // says nothing about the place

/// Where [e] is: its innermost named widget and the one around it.
String _owner(Element e) {
  final names = <String>[];
  e.visitAncestorElements((a) {
    final name = '${a.widget.runtimeType}';
    if (_named.contains(name)) names.add(name);
    return names.length < 2;
  });
  return names.join(' < ');
}

/// A unit, a range, a number with its unit in a sentence, and a time with its AM or PM.
final _together = RegExp(
  r'(\d+–)?\d+(\.\d+)?[ \u00a0](mg/\u2060?dL|kg|cm|g|kcal|غ|سعرة)(?![\p{L}\p{M}])'
  r'|mg/\u2060?dL|\d+–\u2060?\d+|\d+:\d\d\s([AP]M|[صم])(?![\p{L}\p{M}])',
  unicode: true,
);

/// Whether the characters from [start] to [end] are on one line.
bool _oneLine(RenderParagraph p, int start, int end) {
  final boxes = p.getBoxesForSelection(
    TextSelection(baseOffset: start, extentOffset: end),
  );
  // a number and its unit have different heights
  return boxes.every(
    (a) => boxes.every((b) => a.top < b.bottom - 1 && b.top < a.bottom - 1),
  );
}

/// Whether a line ends inside a word. Flutter's longest word goes from space to space, but a line
/// may also end after a hyphen, or where the app allows it with an invisible space.
bool _breaksWord(RenderParagraph p, String text) {
  for (var i = 1; i < text.length; i++) {
    if (RegExp(r'[\s\u200b]').hasMatch(text[i]) ||
        RegExp(r'[\s\u200b-]').hasMatch(text[i - 1])) {
      continue;
    }
    if (!_oneLine(p, i - 1, i + 1)) return true;
  }
  return false;
}

/// Every layout problem on the screen that is showing now.
List<Problem> layoutProblems() {
  final problems = <Problem>[];
  void add(Fault fault, Element e, String text, String size) =>
      problems.add((fault: fault, widget: _owner(e), text: text, size: size));

  bool showing(Element e) => ModalRoute.of(e)?.isCurrent ?? true;

  // the text size of the phone, before any widget limits it
  final asked = MediaQuery.textScalerOf(
    find.byType(Navigator).evaluate().first,
  );

  for (final e in find.byType(RichText).evaluate().where(showing)) {
    final p = e.renderObject! as RenderParagraph;
    final text = p.text.toPlainText();
    // an icon, or not laid out
    if (text.runes.length < 2 || !p.hasSize) continue;
    final width = p.size.width, height = p.size.height;
    final word = p.getMinIntrinsicWidth(double.infinity);
    final line = p.getMaxIntrinsicWidth(double.infinity);
    final needed = p.getMaxIntrinsicHeight(width);
    final oneLine = !p.softWrap || p.overflow == TextOverflow.ellipsis;
    if (p.didExceedMaxLines ||
        (oneLine && p.maxLines == null && line > width + .5)) {
      add(Fault.cut, e, text, 'needs ${line.ceil()} px, has ${width.floor()}');
    } else if (word > width + .5 && _breaksWord(p, text)) {
      final size = 'longest word ${word.ceil()} px, has ${width.floor()}';
      add(Fault.brokenWord, e, text, size);
    } else if (needed > height + 1) {
      final size = 'needs ${needed.ceil()} px of height, has ${height.floor()}';
      add(Fault.tooTall, e, text, size);
    }
    for (final m in _together.allMatches(text)) {
      if (!_oneLine(p, m.start, m.end)) {
        add(Fault.apart, e, text, '"${m[0]}" is on two lines');
      }
    }
    // a limited text size, or a FittedBox or another transform around the text
    final factor =
        p.textScaler.scale(20) /
        asked.scale(20) *
        p.getTransformTo(null).storage[0].abs();
    if (factor < .97) {
      final size = 'x${factor.toStringAsFixed(2)} of the size asked for';
      add(Fault.shrunk, e, text, size);
    }
  }
  final flexes = find.byWidgetPredicate((w) => w is Flex);
  for (final e in flexes.evaluate().where(showing)) {
    // Flutter marks a row or column that is too small for its children
    if (!e.renderObject!.toStringShort().contains('OVERFLOWING')) continue;
    final texts = find.descendant(
      of: find.byElementPredicate((x) => x == e),
      matching: find.byType(RichText),
    );
    final text = [
      for (final t in texts.evaluate())
        (t.widget as RichText).text.toPlainText(),
    ].where((t) => t.runes.length > 1).join(' | ');
    add(Fault.overflow, e, text, '${e.widget.runtimeType}');
  }
  return problems;
}

/// The measured values on the screen ("118 mg/dL", "71.35 kg"), each with whether its number and
/// its unit are whole: a number split over two lines reads as another number.
List<({String value, bool whole})> measuredValues() {
  final found = <({String value, bool whole})>[];
  final pattern = RegExp(r'^(\d+(?:\.\d+)?)\s+(mg/dL|kg)$');
  for (final e in find.byType(RichText).evaluate()) {
    if (!(ModalRoute.of(e)?.isCurrent ?? true)) continue;
    final p = e.renderObject! as RenderParagraph;
    for (final m in pattern.allMatches(p.text.toPlainText())) {
      found.add((
        value: m[1]!,
        whole:
            _oneLine(p, m.start, m.start + m[1]!.length) &&
            _oneLine(p, m.end - m[2]!.length, m.end),
      ));
    }
  }
  return found;
}
