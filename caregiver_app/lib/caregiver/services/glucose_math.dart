/// Pure functions that turn the patient's stored readings into what the
/// Caregiver screens show: a class per reading, the chart and the summary
/// numbers. No Firebase here, so they can be tested on their own.
library;

import '../models/models.dart';

/// Glucose bands, the same as the patient app and the doctor dashboard:
/// below 54 critical low, below 70 low, up to 180 in range, up to 250 high,
/// above 250 critical high (mg/dL).
GlucoseClass classifyGlucose(int mgdl) {
  if (mgdl < 54) return GlucoseClass.critLow;
  if (mgdl < 70) return GlucoseClass.low;
  if (mgdl <= 180) return GlucoseClass.ok;
  if (mgdl <= 250) return GlucoseClass.high;
  return GlucoseClass.critHigh;
}

/// The overall status shown next to the patient, from the latest reading:
/// critical when it is critical, controlled when it is outside the target
/// range, otherwise normal. A simple rule for now; the clinic's rules also look
/// at time in range over 14 days.
PatientStatus statusFromLatest(GlucoseReading? latest) {
  if (latest == null) return PatientStatus.normal;
  switch (latest.cls) {
    case GlucoseClass.critLow:
    case GlucoseClass.critHigh:
      return PatientStatus.critical;
    case GlucoseClass.low:
    case GlucoseClass.high:
      return PatientStatus.controlled;
    case GlucoseClass.ok:
      return PatientStatus.normal;
  }
}

/// A notification the patient app wrote for the caregiver as an alert, or null
/// for a kind this app does not show. [glucose] is missing when the patient
/// does not share glucose. [note] is what the patient typed with an SOS; it is
/// kept for an SOS only (the message of a glucose alert is the patient app's
/// own generic text, not something the patient wrote). [read] is the
/// notification's own `read` flag, which only the caregiver sets.
CaregiverAlert? alertFromNotification({
  required String id,
  required String kind,
  required DateTime time,
  num? glucose,
  String readingId = '',
  String note = '',
  bool read = false,
}) {
  final AlertKind k;
  switch (kind) {
    case 'critical_high':
      k = AlertKind.critHigh;
    case 'critical_low':
      k = AlertKind.critLow;
    case 'sos':
      k = AlertKind.sos;
    default:
      return null;
  }
  return CaregiverAlert(
    id: id,
    kind: k,
    severity: AlertSeverity.critical,
    time: time,
    relatedReadingId: readingId,
    value: glucose?.round(),
    note: k == AlertKind.sos ? note.trim() : '',
    read: read,
  );
}

/// Who the caregiver calls from "Emergency contact". The patient app has no
/// separate emergency contact yet, so this is the patient: their own phone
/// number. Without a number the contact is empty ([EmergencyContact.hasPhone]
/// is false) and the screens say so instead of showing a button that dials
/// nothing.
EmergencyContact contactForPatient({
  required LocalizedText name,
  required LocalizedText initials,
  required String phone,
}) {
  final String number = phone.trim();
  if (number.isEmpty) {
    return const EmergencyContact(
      name: LocalizedText('', ''),
      relation: LocalizedText('', ''),
      phone: '',
      initials: LocalizedText('', ''),
    );
  }
  return EmergencyContact(
    name: name,
    relation: const LocalizedText('Patient', 'المريض'),
    phone: number,
    initials: initials,
  );
}

/// The patient app saves when a manual reading was taken as a code. Without
/// one (or for sensor readings) it counts as a random reading.
ReadingType readingTypeFor(String? timing) {
  switch (timing) {
    case 'fasting':
      return ReadingType.fbs;
    case 'after_meal':
      return ReadingType.ppbs;
    default:
      return ReadingType.rbs;
  }
}

/// The patient app's `source` field -> the source shown to the caregiver.
ReadingSource readingSourceFor(String source) {
  switch (source) {
    case 'dexcom':
    case 'sensor':
      return ReadingSource.sensor;
    case 'simulator':
      return ReadingSource.simulator;
    default:
      return ReadingSource.manual;
  }
}

/// A stored reading as the Caregiver module models it.
GlucoseReading caregiverReading({
  required String id,
  required double value,
  required DateTime time,
  required String source,
  String? timing,
}) {
  final int v = value.round();
  return GlucoseReading(
    id: id,
    value: v,
    type: readingTypeFor(timing),
    source: readingSourceFor(source),
    time: time,
    cls: classifyGlucose(v),
  );
}

// ---- Chart and summary ---------------------------------------------------------

const List<String> _weekEn = <String>['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const List<String> _weekAr = <String>['إثن', 'ثلا', 'أرب', 'خمي', 'جمع', 'سبت', 'أحد'];

DateTime _startOfDay(DateTime t) => DateTime(t.year, t.month, t.day);

DateTime _addDays(DateTime d, int n) => DateTime(d.year, d.month, d.day + n);

String _hhmm(DateTime t) =>
    '${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}';

String _signed(int v) => v > 0 ? '+$v' : '$v';

/// Readings from [from] (included) to [to] (excluded).
List<GlucoseReading> _within(List<GlucoseReading> all, DateTime from, DateTime to) =>
    all.where((GlucoseReading r) => !r.time.isBefore(from) && r.time.isBefore(to)).toList();

int _mean(List<GlucoseReading> group) {
  int sum = 0;
  for (final GlucoseReading r in group) {
    sum += r.value;
  }
  return (sum / group.length).round();
}

/// Days covered by a range, counting today.
int _daysIn(ChartRange range) {
  switch (range) {
    case ChartRange.day:
      return 1;
    case ChartRange.week:
      return 7;
    case ChartRange.month:
      return 30;
  }
}

/// One point per time slot that has readings: every 3 hours for today, one per
/// day for the last 7 days, one per 3 days for the last 30. Null when the range
/// has no readings. [readings] may be in any order.
ChartSeries? buildChart(List<GlucoseReading> readings, ChartRange range, DateTime now) {
  final DateTime today = _startOfDay(now);
  final List<int> values = <int>[];
  final List<LocalizedText> labels = <LocalizedText>[];

  void add(List<GlucoseReading> group, LocalizedText label) {
    if (group.isEmpty) return;
    values.add(_mean(group));
    labels.add(label);
  }

  switch (range) {
    case ChartRange.day:
      {
        final List<GlucoseReading> list = _within(readings, today, _addDays(today, 1));
        for (int h = 0; h < 24; h += 3) {
          final List<GlucoseReading> group = list
              .where((GlucoseReading r) => r.time.hour >= h && r.time.hour < h + 3)
              .toList();
          final String text = '${h.toString().padLeft(2, '0')}:00';
          add(group, LocalizedText(text, text));
        }
      }
    case ChartRange.week:
      {
        for (int i = 6; i >= 0; i--) {
          final DateTime day = _addDays(today, -i);
          final int w = day.weekday - 1;
          add(_within(readings, day, _addDays(day, 1)), LocalizedText(_weekEn[w], _weekAr[w]));
        }
      }
    case ChartRange.month:
      {
        for (int i = 9; i >= 0; i--) {
          final DateTime start = _addDays(today, -(i * 3 + 2));
          final String text = '${start.day}';
          add(_within(readings, start, _addDays(start, 3)), LocalizedText(text, text));
        }
      }
  }
  if (values.isEmpty) return null;
  return ChartSeries(values, labels);
}

/// Average, share of readings low / in range / high, extremes and the change
/// against the start of the day or the previous period. Null when the range has
/// no readings.
RangeStats? buildStats(List<GlucoseReading> readings, ChartRange range, DateTime now) {
  final DateTime today = _startOfDay(now);
  final int days = _daysIn(range);
  final DateTime from = _addDays(today, 1 - days);
  final List<GlucoseReading> list = _within(readings, from, _addDays(today, 1));
  if (list.isEmpty) return null;

  final int n = list.length;
  final int avg = _mean(list);
  int lowest = list.first.value;
  int highest = list.first.value;
  int low = 0;
  int high = 0;
  for (final GlucoseReading r in list) {
    if (r.value < lowest) lowest = r.value;
    if (r.value > highest) highest = r.value;
    if (r.value < 70) low++;
    if (r.value > 180) high++;
  }
  int lowPct = (low * 100 / n).round();
  int highPct = (high * 100 / n).round();
  int okPct = 100 - lowPct - highPct;
  if (okPct < 0) {
    // rounding pushed the total over 100: take the excess from the larger share
    if (highPct >= lowPct) {
      highPct += okPct;
    } else {
      lowPct += okPct;
    }
    okPct = 0;
  }

  final LocalizedText trend;
  if (range == ChartRange.day) {
    final List<GlucoseReading> byTime = List<GlucoseReading>.of(list)
      ..sort((GlucoseReading a, GlucoseReading b) => a.time.compareTo(b.time));
    if (n < 2) {
      trend = const LocalizedText('First reading today', 'أول قياس اليوم');
    } else {
      final int diff = byTime.last.value - byTime.first.value;
      final String at = _hhmm(byTime.first.time);
      trend = LocalizedText(
        '${_signed(diff)} mg/dL since $at',
        '${_signed(diff)} mg/dL منذ $at',
      );
    }
  } else {
    final List<GlucoseReading> before = _within(readings, _addDays(from, -days), from);
    if (before.isEmpty) {
      trend = const LocalizedText('No earlier data to compare', 'لا توجد بيانات سابقة للمقارنة');
    } else {
      final int prev = _mean(before);
      final int pct = ((avg - prev) * 100 / prev).round();
      trend = range == ChartRange.week
          ? LocalizedText('${_signed(pct)}% vs previous week', '${_signed(pct)}% عن الأسبوع السابق')
          : LocalizedText('${_signed(pct)}% vs previous month', '${_signed(pct)}% عن الشهر السابق');
    }
  }

  return RangeStats(
    average: avg,
    inRangePercent: okPct,
    lowPercent: lowPct,
    highPercent: highPct,
    lowest: lowest,
    highest: highest,
    count: n,
    trend: trend,
  );
}

// ---- Health reports ----------------------------------------------------------------

const List<String> _monthShortEn = <String>[
  'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
];

const List<String> _monthFullEn = <String>[
  'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December',
];

const List<String> _monthAr = <String>[
  'يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو',
  'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر',
];

/// How many reports each period lists at most, newest first. A day, week or
/// month without a single reading has no report and is left out.
const Map<ReportPeriod, int> kReportCounts = <ReportPeriod, int>{
  ReportPeriod.daily: 7,
  ReportPeriod.weekly: 4,
  ReportPeriod.monthly: 3,
};

/// The time span of report number [index] of [period] (0 is the newest):
/// [start] is included, [end] is not.
/// - daily: one calendar day, 0 is today;
/// - weekly: seven days in a row, 0 ends today (the same week as the chart);
/// - monthly: one calendar month, 0 is this month so far.
({DateTime start, DateTime end}) reportWindow(ReportPeriod period, int index, DateTime now) {
  final DateTime today = _startOfDay(now);
  switch (period) {
    case ReportPeriod.daily:
      {
        final DateTime day = _addDays(today, -index);
        return (start: day, end: _addDays(day, 1));
      }
    case ReportPeriod.weekly:
      {
        final DateTime end = _addDays(today, 1 - index * 7);
        return (start: _addDays(end, -7), end: end);
      }
    case ReportPeriod.monthly:
      {
        final DateTime start = DateTime(now.year, now.month - index);
        return (start: start, end: DateTime(start.year, start.month + 1));
      }
  }
}

LocalizedText _dayText(DateTime d) =>
    LocalizedText('${_monthShortEn[d.month - 1]} ${d.day}', '${d.day} ${_monthAr[d.month - 1]}');

LocalizedText _reportLabel(ReportPeriod period, int index, DateTime start, DateTime end) {
  switch (period) {
    case ReportPeriod.daily:
      {
        final LocalizedText day = _dayText(start);
        if (index == 0) return LocalizedText('Today so far, ${day.en}', 'اليوم حتى الآن، ${day.ar}');
        if (index == 1) return LocalizedText('Yesterday, ${day.en}', 'أمس، ${day.ar}');
        return day;
      }
    case ReportPeriod.weekly:
      {
        final DateTime last = _addDays(end, -1);
        final String en = '${_dayText(start).en} – ${_dayText(last).en}';
        final String ar = start.month == last.month
            ? '${start.day} – ${last.day} ${_monthAr[last.month - 1]}'
            : '${_dayText(start).ar} – ${_dayText(last).ar}';
        return LocalizedText(en, ar);
      }
    case ReportPeriod.monthly:
      {
        final String en = '${_monthFullEn[start.month - 1]} ${start.year}';
        final String ar = '${_monthAr[start.month - 1]} ${start.year}';
        return index == 0
            ? LocalizedText('$en (so far)', '$ar (حتى الآن)')
            : LocalizedText(en, ar);
      }
  }
}

const LocalizedText _noEarlier = LocalizedText(
  'No earlier data to compare',
  'لا توجد بيانات سابقة للمقارنة',
);

/// The average against the report before it ("+8% vs yesterday").
LocalizedText _reportTrend(
  ReportPeriod period,
  int index,
  DateTime now,
  int average,
  List<GlucoseReading> readings,
  DateTime? loadedFrom,
) {
  final ({DateTime start, DateTime end}) prev = reportWindow(period, index + 1, now);
  // a window that starts before the oldest reading we hold may be incomplete
  if (loadedFrom != null && prev.start.isBefore(loadedFrom)) return _noEarlier;
  final List<GlucoseReading> before = _within(readings, prev.start, prev.end);
  if (before.isEmpty) return _noEarlier;
  final int prevAverage = _mean(before);
  if (prevAverage <= 0) return _noEarlier;
  final String change = _signed(((average - prevAverage) * 100 / prevAverage).round());
  switch (period) {
    case ReportPeriod.daily:
      return index == 0
          ? LocalizedText('$change% vs yesterday', '$change% عن أمس')
          : LocalizedText('$change% vs previous day', '$change% عن اليوم السابق');
    case ReportPeriod.weekly:
      return LocalizedText('$change% vs previous week', '$change% عن الأسبوع السابق');
    case ReportPeriod.monthly:
      return LocalizedText(
        '$change% vs ${_monthFullEn[prev.start.month - 1]}',
        '$change% عن ${_monthAr[prev.start.month - 1]}',
      );
  }
}

/// The health reports of [period] built from the patient's readings, newest
/// first: how many readings were in range, high, low or critical, the average
/// and the change against the report before. [alerts] give the critical alerts
/// the caregiver received in the same span.
///
/// [loadedFrom] is the time of the oldest reading we hold when the list was
/// cut at its limit (null when we hold everything). A report that starts before
/// it could miss readings, so it is not built.
List<HealthReport> buildReports(
  List<GlucoseReading> readings,
  List<CaregiverAlert> alerts,
  ReportPeriod period,
  DateTime now, {
  DateTime? loadedFrom,
}) {
  final List<HealthReport> reports = <HealthReport>[];
  for (int i = 0; i < kReportCounts[period]!; i++) {
    final ({DateTime start, DateTime end}) w = reportWindow(period, i, now);
    if (loadedFrom != null && w.start.isBefore(loadedFrom)) break;
    final List<GlucoseReading> list = _within(readings, w.start, w.end);
    if (list.isEmpty) continue;

    int lowest = list.first.value;
    int highest = list.first.value;
    int inRange = 0;
    int high = 0;
    int low = 0;
    int critical = 0;
    for (final GlucoseReading r in list) {
      if (r.value < lowest) lowest = r.value;
      if (r.value > highest) highest = r.value;
      switch (r.cls) {
        case GlucoseClass.ok:
          inRange++;
        case GlucoseClass.high:
          high++;
        case GlucoseClass.low:
          low++;
        case GlucoseClass.critHigh:
        case GlucoseClass.critLow:
          critical++;
      }
    }
    final int average = _mean(list);
    reports.add(
      HealthReport(
        period: period,
        index: i,
        label: _reportLabel(period, i, w.start, w.end),
        average: average,
        lowest: lowest,
        highest: highest,
        count: list.length,
        inRange: inRange,
        high: high,
        low: low,
        critical: critical,
        abnormal: high + low + critical,
        criticalAlerts: alerts
            .where((CaregiverAlert a) =>
                a.isCritical && !a.time.isBefore(w.start) && a.time.isBefore(w.end))
            .length,
        trend: _reportTrend(period, i, now, average, readings, loadedFrom),
        start: w.start,
        end: w.end,
      ),
    );
  }
  return reports;
}

/// The chart of one report: every 3 hours for a day, one point per day for a
/// week, one per 3 days for a month. Null when [report] has no span (a demo
/// report) or the span has no readings.
ChartSeries? buildReportChart(List<GlucoseReading> readings, HealthReport report) {
  final DateTime? start = report.start;
  final DateTime? end = report.end;
  if (start == null || end == null) return null;
  switch (report.period) {
    case ReportPeriod.daily:
      return buildChart(readings, ChartRange.day, start);
    case ReportPeriod.weekly:
      return buildChart(readings, ChartRange.week, _addDays(end, -1));
    case ReportPeriod.monthly:
      {
        final List<int> values = <int>[];
        final List<LocalizedText> labels = <LocalizedText>[];
        for (DateTime b = start; b.isBefore(end); b = _addDays(b, 3)) {
          final DateTime next = _addDays(b, 3);
          final List<GlucoseReading> group = _within(readings, b, next.isAfter(end) ? end : next);
          if (group.isEmpty) continue;
          values.add(_mean(group));
          labels.add(LocalizedText('${b.day}', '${b.day}'));
        }
        return values.isEmpty ? null : ChartSeries(values, labels);
      }
  }
}
