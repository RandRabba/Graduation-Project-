// The hint under the manual weight form says which value is missing for the BMI.
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/theme.dart';
import 'package:patient_interface/weight_history_screen.dart';

void main() {
  const hints = {
    'en': (
      weight: 'Add your weight to see your BMI.',
      height: 'Add your height to see your BMI.',
    ),
    'ar': (
      weight: 'أضف وزنك لرؤية مؤشر كتلة الجسم.',
      height: 'أضف طولك لرؤية مؤشر كتلة الجسم.',
    ),
  };

  for (final MapEntry(key: lang, value: hint) in hints.entries) {
    testWidgets('BMI hint: the weight first, then the height ($lang)', (
      t,
    ) async {
      t.view.physicalSize = const Size(400, 1600);
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.reset);
      await t.pumpWidget(
        MaterialApp(
          theme: buildTheme(Brightness.light),
          locale: Locale(lang),
          supportedLocales: L10n.supported,
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: const Scaffold(body: ManualWeightSheet()),
        ),
      );
      Future<String> shown(String weight, String height) async {
        await t.enterText(find.byKey(const ValueKey('weight-kg')), weight);
        await t.enterText(find.byKey(const ValueKey('weight-height')), height);
        await t.pump();
        return t.widget<Text>(find.byKey(const ValueKey('bmi-preview'))).data!;
      }

      expect(await shown('', ''), hint.weight);
      expect(await shown('', '175'), hint.weight);
      expect(await shown('1', '175'), hint.weight, reason: 'below 2 kg');
      expect(await shown('301', '175'), hint.weight, reason: 'above 300 kg');
      expect(await shown('70', ''), hint.height);
      expect(await shown('70', '20'), hint.height, reason: 'below 50 cm');
      expect(await shown('70', '175'), contains('22.9'));
    });
  }
}
