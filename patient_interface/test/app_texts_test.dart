// The "About DMS" text and the texts of Notifications promise only what the app does.
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/common.dart';
import 'package:patient_interface/l10n.dart';

/// Pairing, meal analysis, a health chat, and updates.
const _notInTheApp = {
  'en': ['sensor', 'pair', 'analy', 'chat', 'health question', 'update'],
  'ar': ['مستشعر', 'إقران', 'تحليل', 'محادثة', 'الأسئلة', 'تحديث'],
};

/// The list of notifications has nothing from the doctor.
const _notInTheList = {
  'en': ['doctor', 'reminder'],
  'ar': ['طبيب', 'تذكير'],
};

/// Meals are lost when the app restarts, so "About DMS" does not say it keeps them.
const _notKept = {'en': 'meal', 'ar': 'وجب'};

void main() {
  for (final lang in ['en', 'ar']) {
    testWidgets('About and Notifications promise only what exists ($lang)', (
      t,
    ) async {
      await t.pumpWidget(
        MaterialApp(
          locale: Locale(lang),
          supportedLocales: L10n.supported,
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: const Placeholder(),
        ),
      );
      final context = t.element(find.byType(Placeholder));
      final about = context.tr('about_body');
      final subtitle = context.tr('alerts_subtitle'); // with its placeholders
      final empty = context.tr('no_alerts_body');

      void without(String text, List<String> words) {
        for (final word in words) {
          expect(text.toLowerCase(), isNot(contains(word.toLowerCase())));
        }
      }

      for (final text in [about, subtitle]) {
        without(text, [kSensorName, 'Dexcom', ..._notInTheApp[lang]!]);
      }
      without(about, [_notKept[lang]!]);
      for (final text in [subtitle, empty]) {
        without(text, _notInTheList[lang]!);
      }
      expect(subtitle, contains('{low}–{high} mg/dL'));
    });
  }
}
