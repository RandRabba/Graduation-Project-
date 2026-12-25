// A number and its unit stay on one line, only in how the text is drawn.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/common.dart';

void main() {
  test('a number is joined to its unit, a time to its AM or PM', () {
    const n = '\u00a0', j = '\u2060';
    expect(glued('Low glucose: 65 mg/dL.'), 'Low glucose: 65${n}mg/${j}dL.');
    expect(glued('70–180 mg/dL'), '70–${j}180${n}mg/${j}dL');
    expect(glued('Height 161 cm · BMI 27.4'), 'Height 161${n}cm · BMI 27.4');
    expect(glued('Dec 8 · 1:33 PM'), 'Dec 8 · 1:33${n}PM');
    expect(glued('اليوم, 6:40 م'), 'اليوم, 6:40$nم');
    expect(glued('38 غ كربوهيدرات'), '38$nغ كربوهيدرات');
    expect(
      glued('Mi Smart Scale 2 · Dexcom G7'),
      'Mi Smart Scale${n}2 · Dexcom${n}G7',
    );
  });

  test('other text stays as it is', () {
    for (final s in [
      '3 meals',
      '12 grapes',
      '8 أحرف على الأقل',
      '20 of 30',
      '',
    ]) {
      expect(glued(s), s);
    }
  });

  testWidgets('finders and screen readers get the text as given', (t) async {
    final semantics = t.ensureSemantics();
    await t.pumpWidget(
      const MaterialApp(home: Center(child: GluedText('Now 118 mg/dL'))),
    );
    expect(find.text('Now 118 mg/dL'), findsOneWidget);
    expect(find.bySemanticsLabel('Now 118 mg/dL'), findsOneWidget);
    expect(
      t.widget<RichText>(find.byType(RichText)).text.toPlainText(),
      glued('Now 118 mg/dL'),
    );
    semantics.dispose();
  });
}
