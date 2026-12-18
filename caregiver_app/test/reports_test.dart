// The health reports of the Caregiver module: built from the readings the
// patient shares, one per day, week or month.
import 'package:flutter_test/flutter_test.dart';

import 'package:caregiver_app/caregiver/models/models.dart';
import 'package:caregiver_app/caregiver/services/glucose_math.dart';

GlucoseReading _r(int value, DateTime time, {String id = ''}) => GlucoseReading(
  id: id.isEmpty ? 'r${time.microsecondsSinceEpoch}-$value' : id,
  value: value,
  type: ReadingType.rbs,
  source: ReadingSource.manual,
  time: time,
  cls: classifyGlucose(value),
);

CaregiverAlert _alert(
  DateTime time, {
  AlertSeverity severity = AlertSeverity.critical,
}) => CaregiverAlert(
  id: 'a${time.microsecondsSinceEpoch}',
  kind: severity == AlertSeverity.critical ? AlertKind.critLow : AlertKind.high,
  severity: severity,
  time: time,
  relatedReadingId: '',
  value: 45,
  read: false,
);

void main() {
  // Friday 18 Dec 2026, 15:00
  final DateTime now = DateTime(2026, 12, 18, 15);

  group('reportWindow', () {
    test('daily: one calendar day, 0 is today', () {
      final w0 = reportWindow(ReportPeriod.daily, 0, now);
      expect(w0.start, DateTime(2026, 12, 18));
      expect(w0.end, DateTime(2026, 12, 19));
      final w1 = reportWindow(ReportPeriod.daily, 1, now);
      expect(w1.start, DateTime(2026, 12, 17));
      expect(w1.end, DateTime(2026, 12, 18));
    });

    test('weekly: seven days in a row, 0 ends today', () {
      final w0 = reportWindow(ReportPeriod.weekly, 0, now);
      expect(w0.start, DateTime(2026, 12, 12));
      expect(w0.end, DateTime(2026, 12, 19));
      final w1 = reportWindow(ReportPeriod.weekly, 1, now);
      expect(w1.start, DateTime(2026, 12, 5));
      expect(w1.end, DateTime(2026, 12, 12));
    });

    test('monthly: one calendar month, 0 is this month', () {
      final w0 = reportWindow(ReportPeriod.monthly, 0, now);
      expect(w0.start, DateTime(2026, 12, 1));
      expect(w0.end, DateTime(2027, 1, 1));
      final w2 = reportWindow(ReportPeriod.monthly, 2, now);
      expect(w2.start, DateTime(2026, 10, 1));
      expect(w2.end, DateTime(2026, 11, 1));
    });

    test('the month before January is December of the year before', () {
      final w1 = reportWindow(ReportPeriod.monthly, 1, DateTime(2027, 1, 10));
      expect(w1.start, DateTime(2026, 12, 1));
      expect(w1.end, DateTime(2027, 1, 1));
      final w3 = reportWindow(ReportPeriod.monthly, 3, DateTime(2027, 1, 10));
      expect(w3.start, DateTime(2026, 10, 1));
    });

    test('windows next to each other leave no gap and no overlap', () {
      for (final ReportPeriod p in ReportPeriod.values) {
        for (int i = 0; i < 5; i++) {
          expect(
            reportWindow(p, i + 1, now).end,
            reportWindow(p, i, now).start,
            reason: '$p $i',
          );
        }
      }
    });
  });

  group('buildReports: one day', () {
    final List<GlucoseReading> readings = <GlucoseReading>[
      // today: in range, high, low, critical low, critical high
      _r(100, DateTime(2026, 12, 18, 7)),
      _r(200, DateTime(2026, 12, 18, 9)),
      _r(60, DateTime(2026, 12, 18, 11)),
      _r(40, DateTime(2026, 12, 18, 12)),
      _r(300, DateTime(2026, 12, 18, 13)),
      // yesterday
      _r(100, DateTime(2026, 12, 17, 8)),
      _r(100, DateTime(2026, 12, 17, 20)),
    ];

    test('counts, average and extremes of today', () {
      final HealthReport today = buildReports(
        readings,
        const <CaregiverAlert>[],
        ReportPeriod.daily,
        now,
      ).first;
      expect(today.index, 0);
      expect(today.period, ReportPeriod.daily);
      expect(today.count, 5);
      expect(today.average, 140); // (100+200+60+40+300)/5
      expect(today.lowest, 40);
      expect(today.highest, 300);
      expect(today.inRange, 1);
      expect(today.high, 1);
      expect(today.low, 1);
      expect(today.critical, 2);
      expect(today.abnormal, 4);
      expect(
        today.inRange + today.high + today.low + today.critical,
        today.count,
      );
    });

    test('the span, the labels and the change against yesterday', () {
      final List<HealthReport> reports = buildReports(
        readings,
        const <CaregiverAlert>[],
        ReportPeriod.daily,
        now,
      );
      expect(reports, hasLength(2));
      expect(reports[0].start, DateTime(2026, 12, 18));
      expect(reports[0].end, DateTime(2026, 12, 19));
      expect(reports[0].label.en, 'Today so far, Dec 18');
      expect(reports[0].label.ar, 'اليوم حتى الآن، 18 ديسمبر');
      expect(reports[0].trend.en, '+40% vs yesterday'); // 140 against 100
      expect(reports[0].trend.ar, '+40% عن أمس');
      expect(reports[1].index, 1);
      expect(reports[1].label.en, 'Yesterday, Dec 17');
      expect(reports[1].label.ar, 'أمس، 17 ديسمبر');
      expect(reports[1].average, 100);
      expect(reports[1].abnormal, 0);
      expect(reports[1].trend.en, 'No earlier data to compare');
    });

    test(
      'a day without readings has no report; the others keep their own index',
      () {
        final List<HealthReport> reports = buildReports(
          <GlucoseReading>[_r(110, DateTime(2026, 12, 15, 8))],
          const <CaregiverAlert>[],
          ReportPeriod.daily,
          now,
        );
        expect(reports, hasLength(1));
        expect(reports.single.index, 3);
        expect(reports.single.label.en, 'Dec 15');
        expect(reports.single.label.ar, '15 ديسمبر');
      },
    );

    test('older than the list asks for: no report', () {
      final List<HealthReport> reports = buildReports(
        <GlucoseReading>[_r(110, DateTime(2026, 12, 1, 8))],
        const <CaregiverAlert>[],
        ReportPeriod.daily,
        now,
      );
      expect(reports, isEmpty);
    });

    test('no readings, no reports, in every period', () {
      for (final ReportPeriod p in ReportPeriod.values) {
        expect(
          buildReports(
            const <GlucoseReading>[],
            const <CaregiverAlert>[],
            p,
            now,
          ),
          isEmpty,
        );
      }
    });

    test('the order of the readings does not matter', () {
      final List<HealthReport> a = buildReports(
        readings,
        const <CaregiverAlert>[],
        ReportPeriod.daily,
        now,
      );
      final List<HealthReport> b = buildReports(
        readings.reversed.toList(),
        const <CaregiverAlert>[],
        ReportPeriod.daily,
        now,
      );
      expect(
        b.map((HealthReport r) => r.average).toList(),
        a.map((HealthReport r) => r.average).toList(),
      );
      expect(
        b.map((HealthReport r) => r.count).toList(),
        a.map((HealthReport r) => r.count).toList(),
      );
    });

    test('a reading at midnight belongs to the new day', () {
      final List<HealthReport> reports = buildReports(
        <GlucoseReading>[
          _r(100, DateTime(2026, 12, 17, 23, 59)),
          _r(120, DateTime(2026, 12, 18)),
        ],
        const <CaregiverAlert>[],
        ReportPeriod.daily,
        now,
      );
      expect(reports[0].count, 1);
      expect(reports[0].average, 120);
      expect(reports[1].count, 1);
      expect(reports[1].average, 100);
    });
  });

  group('buildReports: the glucose bands', () {
    test(
      'each reading lands in exactly one band, at the edges of the thresholds',
      () {
        // value -> expected band: 0 critical, 1 low, 2 in range, 3 high
        const Map<int, int> band = <int, int>{
          20: 0,
          53: 0,
          54: 1,
          69: 1,
          70: 2,
          180: 2,
          181: 3,
          250: 3,
          251: 0,
          600: 0,
        };
        for (final MapEntry<int, int> e in band.entries) {
          final HealthReport r = buildReports(
            <GlucoseReading>[_r(e.key, DateTime(2026, 12, 18, 8))],
            const <CaregiverAlert>[],
            ReportPeriod.daily,
            now,
          ).single;
          final List<int> got = <int>[r.critical, r.low, r.inRange, r.high];
          final List<int> want = <int>[0, 0, 0, 0]..[e.value] = 1;
          expect(got, want, reason: '${e.key} mg/dL');
          expect(r.count, 1);
          expect(r.abnormal, e.value == 2 ? 0 : 1, reason: '${e.key} mg/dL');
        }
      },
    );

    test('the numbers of a week of readings add up', () {
      final List<GlucoseReading> readings = <GlucoseReading>[
        for (int d = 0; d < 7; d++)
          for (final int v in <int>[45, 65, 100, 150, 210, 280])
            _r(v + d, DateTime(2026, 12, 18 - d, 6 + v ~/ 50)),
      ];
      final HealthReport w = buildReports(
        readings,
        const <CaregiverAlert>[],
        ReportPeriod.weekly,
        now,
      ).first;
      expect(w.count, 42);
      expect(w.inRange + w.high + w.low + w.critical, w.count);
      expect(w.abnormal, w.high + w.low + w.critical);
    });
  });

  group('buildReports: critical alerts', () {
    test('only critical alerts of that day count', () {
      final List<HealthReport> reports = buildReports(
        <GlucoseReading>[
          _r(40, DateTime(2026, 12, 18, 8)),
          _r(100, DateTime(2026, 12, 17, 8)),
        ],
        <CaregiverAlert>[
          _alert(DateTime(2026, 12, 18, 8, 1)),
          _alert(DateTime(2026, 12, 18, 9)),
          _alert(DateTime(2026, 12, 18, 10), severity: AlertSeverity.warning),
          _alert(DateTime(2026, 12, 17, 23, 59)),
          _alert(DateTime(2026, 12, 19)),
        ],
        ReportPeriod.daily,
        now,
      );
      expect(reports[0].criticalAlerts, 2);
      expect(reports[1].criticalAlerts, 1);
    });
  });

  group('buildReports: one week', () {
    test('the label and the change against the week before', () {
      final List<GlucoseReading> readings = <GlucoseReading>[
        _r(150, DateTime(2026, 12, 14, 8)),
        _r(150, DateTime(2026, 12, 18, 8)),
        _r(100, DateTime(2026, 12, 6, 8)),
      ];
      final List<HealthReport> reports = buildReports(
        readings,
        const <CaregiverAlert>[],
        ReportPeriod.weekly,
        now,
      );
      expect(reports, hasLength(2));
      expect(reports[0].label.en, 'Dec 12 – Dec 18');
      expect(reports[0].label.ar, '12 – 18 ديسمبر');
      expect(reports[0].start, DateTime(2026, 12, 12));
      expect(reports[0].end, DateTime(2026, 12, 19));
      expect(reports[0].count, 2);
      expect(reports[0].trend.en, '+50% vs previous week');
      expect(reports[0].trend.ar, '+50% عن الأسبوع السابق');
      expect(reports[1].label.en, 'Dec 5 – Dec 11');
    });

    test('a week over a month end names both months in Arabic', () {
      final List<HealthReport> reports = buildReports(
        <GlucoseReading>[_r(120, DateTime(2027, 1, 1, 8))],
        const <CaregiverAlert>[],
        ReportPeriod.weekly,
        DateTime(2027, 1, 3, 15),
      );
      expect(reports.single.label.en, 'Dec 28 – Jan 3');
      expect(reports.single.label.ar, '28 ديسمبر – 3 يناير');
    });

    test('a lower average is a negative change', () {
      final List<HealthReport> reports = buildReports(
        <GlucoseReading>[
          _r(90, DateTime(2026, 12, 15, 8)),
          _r(200, DateTime(2026, 12, 8, 8)),
        ],
        const <CaregiverAlert>[],
        ReportPeriod.weekly,
        now,
      );
      expect(reports[0].trend.en, '-55% vs previous week'); // 90 against 200
    });
  });

  group('buildReports: one month', () {
    final List<GlucoseReading> readings = <GlucoseReading>[
      _r(160, DateTime(2026, 12, 2, 8)),
      _r(140, DateTime(2026, 12, 18, 8)),
      _r(100, DateTime(2026, 11, 5, 8)),
      _r(100, DateTime(2026, 11, 30, 23, 59)),
    ];

    test('this month so far and the month before', () {
      final List<HealthReport> reports = buildReports(
        readings,
        const <CaregiverAlert>[],
        ReportPeriod.monthly,
        now,
      );
      expect(reports, hasLength(2));
      expect(reports[0].label.en, 'December 2026 (so far)');
      expect(reports[0].label.ar, 'ديسمبر 2026 (حتى الآن)');
      expect(reports[0].count, 2);
      expect(reports[0].average, 150);
      expect(reports[0].trend.en, '+50% vs November');
      expect(reports[0].trend.ar, '+50% عن نوفمبر');
      expect(reports[1].label.en, 'November 2026');
      expect(reports[1].label.ar, 'نوفمبر 2026');
      expect(reports[1].count, 2);
      expect(reports[1].trend.en, 'No earlier data to compare');
    });
  });

  group('buildReports: a list cut at its limit', () {
    final List<GlucoseReading> readings = <GlucoseReading>[
      _r(100, DateTime(2026, 12, 18, 8)),
      _r(100, DateTime(2026, 12, 17, 20)),
      _r(100, DateTime(2026, 12, 17, 8)),
    ];

    test(
      'a report that starts before the oldest reading we hold is not built',
      () {
        final List<HealthReport> reports = buildReports(
          readings,
          const <CaregiverAlert>[],
          ReportPeriod.daily,
          now,
          loadedFrom: DateTime(2026, 12, 17, 8),
        );
        expect(
          reports,
          hasLength(1),
          reason: '17 Dec starts at 00:00, before 08:00',
        );
        expect(reports.single.index, 0);
      },
    );

    test('and nothing is compared with it', () {
      final HealthReport today = buildReports(
        readings,
        const <CaregiverAlert>[],
        ReportPeriod.daily,
        now,
        loadedFrom: DateTime(2026, 12, 17, 8),
      ).single;
      expect(today.trend.en, 'No earlier data to compare');
    });

    test('with everything loaded the same days are built and compared', () {
      final List<HealthReport> reports = buildReports(
        readings,
        const <CaregiverAlert>[],
        ReportPeriod.daily,
        now,
      );
      expect(reports, hasLength(2));
      expect(reports[0].trend.en, '0% vs yesterday');
    });
  });

  group('buildReportChart', () {
    final List<GlucoseReading> readings = <GlucoseReading>[
      _r(100, DateTime(2026, 12, 18, 7)),
      _r(140, DateTime(2026, 12, 18, 8)),
      _r(200, DateTime(2026, 12, 18, 13)),
      _r(110, DateTime(2026, 12, 17, 9)),
      _r(130, DateTime(2026, 12, 2, 9)),
      _r(150, DateTime(2026, 12, 3, 9)),
      _r(170, DateTime(2026, 12, 10, 9)),
    ];

    HealthReport report(ReportPeriod p, int i) => buildReports(
      readings,
      const <CaregiverAlert>[],
      p,
      now,
    ).firstWhere((HealthReport r) => r.index == i);

    test('a demo report has no span, so no chart', () {
      const HealthReport demo = HealthReport(
        period: ReportPeriod.daily,
        index: 0,
        label: LocalizedText('x', 'x'),
        average: 1,
        lowest: 1,
        highest: 1,
        count: 1,
        inRange: 1,
        high: 0,
        low: 0,
        critical: 0,
        abnormal: 0,
        criticalAlerts: 0,
        trend: LocalizedText('x', 'x'),
      );
      expect(buildReportChart(readings, demo), isNull);
    });

    test('a day: a point for each 3 hours that has readings', () {
      final ChartSeries c = buildReportChart(
        readings,
        report(ReportPeriod.daily, 0),
      )!;
      expect(c.labels.map((LocalizedText l) => l.en).toList(), <String>[
        '06:00',
        '12:00',
      ]);
      expect(c.values, <int>[
        120,
        200,
      ]); // 100 and 140 share the 06:00 slot, 200 is in 12:00
    });

    test('yesterday has its own chart', () {
      final ChartSeries c = buildReportChart(
        readings,
        report(ReportPeriod.daily, 1),
      )!;
      expect(c.values, <int>[110]);
      expect(c.labels.single.en, '09:00');
    });

    test(
      'a week: a point for each day that has readings, the last day is the report\'s last',
      () {
        final ChartSeries c = buildReportChart(
          readings,
          report(ReportPeriod.weekly, 0),
        )!;
        expect(c.values, <int>[
          110,
          147,
        ]); // Thu 17: 110, Fri 18: (100+140+200)/3
        expect(c.labels.map((LocalizedText l) => l.en).toList(), <String>[
          'Thu',
          'Fri',
        ]);
      },
    );

    test('a month: a point for each 3 days from the 1st that has readings', () {
      final ChartSeries c = buildReportChart(
        readings,
        report(ReportPeriod.monthly, 0),
      )!;
      // 1-3: 130 and 150 -> 140; 10-12: 170; 16-18: 110, 140, 200, 100 -> 138
      expect(c.labels.map((LocalizedText l) => l.en).toList(), <String>[
        '1',
        '10',
        '16',
      ]);
      expect(c.values, <int>[140, 170, 138]);
    });

    test('a span without readings has no chart', () {
      final HealthReport empty = HealthReport(
        period: ReportPeriod.daily,
        index: 5,
        label: const LocalizedText('x', 'x'),
        average: 1,
        lowest: 1,
        highest: 1,
        count: 1,
        inRange: 1,
        high: 0,
        low: 0,
        critical: 0,
        abnormal: 0,
        criticalAlerts: 0,
        trend: const LocalizedText('x', 'x'),
        start: DateTime(2026, 12, 13),
        end: DateTime(2026, 12, 14),
      );
      expect(buildReportChart(readings, empty), isNull);
    });
  });
}
