import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/summary_screen.dart';
import 'package:patient_interface/theme.dart';

Widget bar(TimeInRangeBar child) => MaterialApp(
  theme: buildTheme(Brightness.light),
  home: Scaffold(body: SizedBox(width: 300, child: child)),
);

/// The colored boxes inside the bar's row (one per segment above 0%).
Finder segments() =>
    find.descendant(of: find.byType(Row), matching: find.byType(ColoredBox));

void main() {
  testWidgets('with readings, every segment fills the bar\'s height', (
    tester,
  ) async {
    await tester.pumpWidget(
      bar(const TimeInRangeBar(low: 10, inRange: 70, high: 20)),
    );
    expect(segments(), findsNWidgets(3));
    for (final e in segments().evaluate()) {
      final size = tester.getSize(find.byWidget(e.widget));
      expect(size.height, 14);
      expect(size.width, greaterThan(0));
    }
    // widths follow the percentages: 10% + 70% + 20% of 300
    final widths = [
      for (final e in segments().evaluate())
        tester.getSize(find.byWidget(e.widget)).width,
    ];
    expect(widths, [30, 210, 60]);
  });

  testWidgets('a 0% segment is left out; the rest still has height', (
    tester,
  ) async {
    await tester.pumpWidget(
      bar(const TimeInRangeBar(low: 0, inRange: 100, high: 0)),
    );
    expect(segments(), findsOneWidget);
    expect(tester.getSize(segments()).height, 14);
  });

  testWidgets('without readings, the grey track keeps its height', (
    tester,
  ) async {
    await tester.pumpWidget(bar(const TimeInRangeBar()));
    expect(segments(), findsNothing);
    final track = find.descendant(
      of: find.byType(TimeInRangeBar),
      matching: find.byType(ColoredBox),
    );
    expect(tester.getSize(track).height, 14);
  });
}
