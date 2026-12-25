import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'app_state.dart';
import 'common.dart';
import 'l10n.dart';
import 'models.dart';
import 'theme.dart';
import 'weight.dart';

/// Bars for daily totals (food), a line for levels (glucose, weight, HbA1c).
enum TrendStyle { line, bars }

/// Something the patient can chart in the Summary's trends card.
enum HealthMetric {
  glucose('mg/dL', Icons.water_drop_rounded, TrendStyle.line, 0),
  carbs('g', Icons.bakery_dining_rounded, TrendStyle.bars, 0),
  protein('g', Icons.egg_alt_rounded, TrendStyle.bars, 0),
  fat('g', Icons.opacity_rounded, TrendStyle.bars, 0),
  calories('kcal', Icons.local_fire_department_rounded, TrendStyle.bars, 0),
  weight('kg', Icons.monitor_weight_rounded, TrendStyle.line, 1),
  hba1c('%', Icons.bloodtype_rounded, TrendStyle.line, 1);

  const HealthMetric(this.unit, this.icon, this.style, this.digits);
  final String unit;
  final IconData icon;
  final TrendStyle style;
  final int digits;

  String get labelKey => 'metric_$name';

  /// Charted one point per measurement at its exact time (not a daily or weekly mean):
  /// weigh-ins are few, and each one matters.
  bool get perReading => this == weight;

  /// What one point means: a daily average, a daily total, or a single result.
  String get basisKey => switch (this) {
    glucose => 'basis_avg',
    weight || hba1c => 'basis_result',
    _ => 'basis_total',
  };

  /// Healthy band drawn behind the chart, when there's a standard one.
  (double, double)? get band => switch (this) {
    glucose => (kTargetLow.toDouble(), kTargetHigh.toDouble()),
    _ => null,
  };
}

typedef TrendPoint = ({DateTime day, double value});

/// The local calendar day of [d] as a whole number. Counted from the date, not from
/// hours, so a day that is 23 or 25 hours long (daylight saving) still counts as one.
int calendarDay(DateTime d) =>
    DateTime.utc(d.year, d.month, d.day).millisecondsSinceEpoch ~/
    Duration.millisecondsPerDay;

/// One period of the trends card: the points to draw and the numbers above the chart.
class TrendWindow {
  const TrendWindow({
    required this.from,
    required this.to,
    required this.points,
    this.average,
    this.lowest,
    this.highest,
  });

  /// First and last local day of the period (both included), at midnight.
  final DateTime from, to;

  /// Oldest first. Only days (or weeks) that have readings: no zeros for gaps.
  final List<TrendPoint> points;

  /// Of the individual readings in the period, not of the points. Null without readings.
  final double? average, lowest, highest;
}

/// The trend of [values] over the [days] local calendar days up to and including
/// [now]'s day: one point per [block] days (counted from the first day of the period and
/// placed on that first day), the mean of the values of its day or block. [values] may
/// come in any order.
TrendWindow valueTrend(
  Iterable<({DateTime at, double value})> values, {
  required DateTime now,
  required int days,
  int block = 1,
}) {
  final to = DateTime(now.year, now.month, now.day);
  final from = DateTime(to.year, to.month, to.day - (days - 1));
  final first = calendarDay(from), last = calendarDay(to);
  final groups = <int, List<double>>{};
  final all = <double>[];
  for (final r in values) {
    final d = calendarDay(r.at);
    if (d < first || d > last) continue;
    all.add(r.value);
    groups.putIfAbsent((d - first) ~/ block, () => []).add(r.value);
  }
  double mean(List<double> v) => v.reduce((a, b) => a + b) / v.length;
  final blocks = groups.keys.toList()..sort();
  return TrendWindow(
    from: from,
    to: to,
    points: [
      for (final b in blocks)
        (
          day: DateTime(from.year, from.month, from.day + b * block),
          value: mean(groups[b]!),
        ),
    ],
    average: all.isEmpty ? null : mean(all),
    lowest: all.isEmpty ? null : all.reduce(math.min),
    highest: all.isEmpty ? null : all.reduce(math.max),
  );
}

/// The glucose trend of the [days] local calendar days up to and including [now]'s day.
///
/// Periods under 90 days get one point per day; 90 days get one point per block of 7
/// days, counted from the first day of the period and placed on that first day. A point
/// is the mean of the readings of its day or block. [readings] may come in any order.
TrendWindow glucoseTrend(
  Iterable<GlucoseReading> readings, {
  required DateTime now,
  required int days,
}) => valueTrend(
  [for (final r in readings) (at: r.at, value: r.value)],
  now: now,
  days: days,
  block: days >= 90 ? 7 : 1,
);

/// The weight trend: one point per weigh-in, at its exact time, oldest first (two
/// weigh-ins on one day are two points, never their mean). Average, lowest and highest
/// are of the individual weigh-ins of the period. [readings] may come in any order.
TrendWindow weightTrend(
  Iterable<WeightReading> readings, {
  required DateTime now,
  required int days,
}) {
  final values = [for (final r in readings) (at: r.at, value: r.kg)];
  // the period and its numbers, worked out as for every other metric
  final w = valueTrend(values, now: now, days: days);
  final first = calendarDay(w.from), last = calendarDay(w.to);
  final points = <TrendPoint>[
    for (final v in values)
      if (calendarDay(v.at) >= first && calendarDay(v.at) <= last)
        (day: v.at, value: v.value),
  ]..sort((a, b) => a.day.compareTo(b.day));
  return TrendWindow(
    from: w.from,
    to: w.to,
    points: points,
    average: w.average,
    lowest: w.lowest,
    highest: w.highest,
  );
}

/// Lets the patient pick a measurement and a period, and charts it.
///
/// Glucose comes from the patient's stored readings ([GlucoseTrendData]) and weight from
/// their stored weigh-ins ([WeightData]). The other measurements are not stored yet, so
/// their charts show the empty state.
class HealthTrendsCard extends StatefulWidget {
  const HealthTrendsCard({super.key, this.now = DateTime.now});

  /// The current time; tests pass a fixed one.
  final DateTime Function() now;

  @override
  State<HealthTrendsCard> createState() => _HealthTrendsCardState();
}

class _HealthTrendsCardState extends State<HealthTrendsCard> {
  static const _periods = [7, 30, 90];

  HealthMetric _metric = HealthMetric.glucose;
  int _period = 0;
  int? _selected;

  void _pick(HealthMetric m) => setState(() {
    _metric = m;
    _selected = null;
  });

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final trend = AppScope.of<GlucoseTrendData>(context);
    final weights = AppScope.of<WeightData>(context);
    final glucose = _metric == HealthMetric.glucose;
    final weight = _metric == HealthMetric.weight;
    // Until the records are loaded the numbers stay empty, even if one was added meanwhile.
    final ready = glucose
        ? trend.loaded
        : weight
        ? weights.loaded
        : true;
    final error = glucose
        ? trend.error
        : weight
        ? weights.error
        : null;
    final days = _periods[_period];
    final window = weight
        ? weightTrend(
            ready ? weights.readings : const <WeightReading>[],
            now: widget.now(),
            days: days,
          )
        : glucoseTrend(
            glucose && ready ? trend.readings : const <GlucoseReading>[],
            now: widget.now(),
            days: days,
          );
    final points = window.points;
    String fmt(double v) => v.toStringAsFixed(_metric.digits);
    final avg = window.average;
    final selected = _selected != null && _selected! < points.length
        ? points[_selected!]
        : null;
    final loc = MaterialLocalizations.of(context);
    final weekly =
        _periods[_period] == 90 && _metric.basisKey != 'basis_result';
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SectionTitle(
            context.tr('trend_title', {'metric': context.tr(_metric.labelKey)}),
            subtitle:
                '${context.tr(weekly ? 'basis_weekly' : _metric.basisKey)} · ${_metric.unit}',
          ),
          const SizedBox(height: Gap.md),
          // measurement picker: one line to scroll sideways, or, with enlarged text, as many lines
          // as it takes, because a chip cut at the edge can no longer be read
          if (MediaQuery.textScalerOf(context).scale(1) > 1)
            LayoutBuilder(
              builder: (context, box) => Wrap(
                spacing: Gap.sm,
                runSpacing: Gap.xs,
                children: [
                  for (final m in HealthMetric.values)
                    _chip(m, maxWidth: box.maxWidth),
                ],
              ),
            )
          else
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  for (final m in HealthMetric.values)
                    Padding(
                      padding: const EdgeInsetsDirectional.only(end: Gap.sm),
                      child: _chip(m),
                    ),
                ],
              ),
            ),
          const SizedBox(height: Gap.md),
          PillTabs(
            labels: [for (final d in _periods) context.tr('period_$d')],
            index: _period,
            onChanged: (i) => setState(() {
              _period = i;
              _selected = null;
            }),
          ),
          const SizedBox(height: Gap.md),
          StatRow([
            Stat(
              context.tr(selected == null ? 'average' : 'selected_value'),
              value: selected != null
                  ? fmt(selected.value)
                  : (avg == null ? '--' : fmt(avg)),
              unit: _metric.unit,
              compact: true,
            ),
            Stat(
              context.tr('lowest'),
              value: window.lowest == null ? '--' : fmt(window.lowest!),
              unit: _metric.unit,
              compact: true,
            ),
            Stat(
              context.tr('highest'),
              value: window.highest == null ? '--' : fmt(window.highest!),
              unit: _metric.unit,
              compact: true,
            ),
          ]),
          if (selected != null)
            Padding(
              padding: const EdgeInsets.only(top: Gap.xs),
              child: GluedText(
                _metric.perReading
                    ? '${loc.formatMediumDate(selected.day)} · '
                          '${loc.formatTimeOfDay(TimeOfDay.fromDateTime(selected.day))}'
                    : loc.formatMediumDate(selected.day),
                key: const ValueKey('trend-selected'),
                style: context.text.labelSmall!.copyWith(color: p.primary),
              ),
            ),
          const SizedBox(height: Gap.lg),
          SizedBox(
            height: 220,
            child: !ready && error != null
                ? (weight
                      ? _failed('weight_error', weights.loading, weights.retry)
                      : _failed('trend_error', trend.loading, trend.retry))
                : !ready
                ? _loading()
                : points.isEmpty
                ? _empty()
                : _TrendChart(
                    key: ValueKey('${_metric.name}-$_period'),
                    points: points,
                    from: window.from,
                    to: window.to,
                    metric: _metric,
                    selected: _selected,
                    onSelect: (i) =>
                        setState(() => _selected = i == _selected ? null : i),
                  ),
          ),
        ],
      ),
    );
  }

  Widget _chip(HealthMetric m, {double maxWidth = double.infinity}) {
    final p = context.palette;
    final on = m == _metric;
    final label = context.tr(m.labelKey);
    final style = context.text.labelLarge!.copyWith(
      fontWeight: FontWeight.w600,
    );
    final withIcon = chipIconFits(context, label, style, maxWidth);
    return ChoiceChip(
      key: ValueKey('metric-${m.name}'),
      avatar: withIcon
          ? Icon(m.icon, size: 18, color: on ? p.onPrimary : p.primary)
          : null,
      labelPadding: withIcon ? null : EdgeInsets.zero,
      label: Text(label),
      selected: on,
      showCheckmark: false,
      selectedColor: p.primary,
      backgroundColor: p.surface,
      side: BorderSide(color: on ? p.primary : p.border),
      labelStyle: TextStyle(
        fontWeight: FontWeight.w600,
        color: on ? p.onPrimary : p.ink,
      ),
      onSelected: (_) => _pick(m),
    );
  }

  /// The frame of the empty, loading and error states.
  Widget _placeholder(List<Widget> children) {
    final p = context.palette;
    return Container(
      width: double.infinity,
      decoration: BoxDecoration(
        color: p.surfaceAlt,
        borderRadius: BorderRadius.circular(Radii.md),
        border: Border.all(color: p.border),
      ),
      padding: const EdgeInsets.all(Gap.lg),
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: children,
      ),
    );
  }

  Widget _empty() => _placeholder([
    IconCircle(_metric.icon, size: 44, color: context.palette.muted),
    const SizedBox(height: Gap.md),
    Text(
      context.tr('trend_empty', {'metric': context.tr(_metric.labelKey)}),
      textAlign: TextAlign.center,
      style: context.text.titleMedium,
    ),
    const SizedBox(height: Gap.xs),
    Text(
      context.tr('trend_empty_body'),
      textAlign: TextAlign.center,
      style: context.text.bodyMedium,
    ),
  ]);

  Widget _loading() => _placeholder([
    const CircularProgressIndicator(),
    const SizedBox(height: Gap.md),
    Text(context.tr('loading'), style: context.text.bodyMedium),
  ]);

  Widget _failed(String messageKey, bool loading, VoidCallback retry) =>
      _placeholder([
        IconCircle(
          Icons.cloud_off_rounded,
          size: 44,
          color: context.palette.muted,
        ),
        const SizedBox(height: Gap.md),
        Text(
          context.tr(messageKey),
          textAlign: TextAlign.center,
          style: context.text.titleMedium,
        ),
        const SizedBox(height: Gap.sm),
        TextButton.icon(
          onPressed: loading ? null : retry,
          icon: const Icon(Icons.refresh_rounded),
          label: Text(context.tr('retry')),
        ),
      ]);
}

class _TrendChart extends StatelessWidget {
  const _TrendChart({
    super.key,
    required this.points,
    required this.from,
    required this.to,
    required this.metric,
    required this.selected,
    required this.onSelect,
  });
  final List<TrendPoint> points;

  /// First and last day of the period: the chart's horizontal extent.
  final DateTime from, to;
  final HealthMetric metric;
  final int? selected;
  final ValueChanged<int> onSelect;

  @override
  Widget build(BuildContext context) {
    final loc = MaterialLocalizations.of(context);
    return LayoutBuilder(
      builder: (context, c) {
        final painter = _TrendPainter(
          points: points,
          from: from,
          to: to,
          metric: metric,
          palette: context.palette,
          selected: selected,
          dateLabel: loc.formatShortMonthDay,
        );
        return Semantics(
          label: context.tr('trend_semantics', {
            'metric': context.tr(metric.labelKey),
            'n': points.length,
          }),
          child: GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTapDown: (d) => onSelect(
              painter.nearest(d.localPosition, Size(c.maxWidth, c.maxHeight)),
            ),
            child: CustomPaint(size: Size.infinite, painter: painter),
          ),
        );
      },
    );
  }
}

class _TrendPainter extends CustomPainter {
  _TrendPainter({
    required this.points,
    required this.from,
    required this.to,
    required this.metric,
    required this.palette,
    required this.selected,
    required this.dateLabel,
  });
  final List<TrendPoint> points;
  final DateTime from, to;
  final HealthMetric metric;
  final AppPalette palette;
  final int? selected;
  final String Function(DateTime) dateLabel;

  static const _left = 42.0, _right = 12.0, _top = 10.0, _bottom = 26.0;

  /// Rounded axis bounds with a little headroom.
  (double, double) get _bounds {
    final vs = [for (final p in points) p.value];
    var lo = vs.reduce(math.min), hi = vs.reduce(math.max);
    final band = metric.band;
    if (band != null) {
      lo = math.min(lo, band.$1);
      hi = math.max(hi, band.$2);
    }
    if (metric.style == TrendStyle.bars) lo = 0;
    final pad = math.max((hi - lo) * .15, metric.digits > 0 ? .5 : 5);
    final step = _step(hi - lo + 2 * pad);
    final min = metric.style == TrendStyle.bars
        ? 0.0
        : ((lo - pad) / step).floor() * step;
    return (math.max(0, min), ((hi + pad) / step).ceil() * step);
  }

  static double _step(double range) {
    final raw = range / 4;
    final mag = math.pow(10, (math.log(raw) / math.ln10).floor()).toDouble();
    for (final m in [1, 2, 2.5, 5, 10]) {
      if (raw <= m * mag) return m * mag;
    }
    return 10 * mag;
  }

  /// Where [day] sits across the period, so days without records leave a visible gap.
  /// Bars get one slot per day; a line runs from the first day to the last. A
  /// per-reading metric (weight) places each point at its exact time, from the first
  /// day's midnight to the end of the last day.
  double _xDay(DateTime day, double w) {
    if (metric.perReading) {
      final start = DateTime(from.year, from.month, from.day);
      final end = DateTime(to.year, to.month, to.day + 1);
      final f =
          day.difference(start).inMilliseconds /
          end.difference(start).inMilliseconds;
      return _left + w * f.clamp(0.0, 1.0);
    }
    final i = calendarDay(day) - calendarDay(from);
    final span = calendarDay(to) - calendarDay(from);
    if (metric.style == TrendStyle.bars) {
      return _left + w * (i + .5) / (span + 1);
    }
    return span == 0 ? _left + w / 2 : _left + w * i / span;
  }

  double _x(int i, double w) => _xDay(points[i].day, w);

  /// The point nearest to a tap at [at] on a chart of [size]: by horizontal distance,
  /// and for a per-reading metric by distance in both directions, so weigh-ins taken
  /// close together (the same day) can each be picked.
  int nearest(Offset at, Size size) {
    final w = size.width - _left - _right;
    var best = 0;
    if (metric.perReading) {
      final y = _y(size);
      double d(int i) => (Offset(_x(i, w), y(points[i].value)) - at).distance;
      for (var i = 1; i < points.length; i++) {
        if (d(i) < d(best)) best = i;
      }
      return best;
    }
    for (var i = 1; i < points.length; i++) {
      if ((_x(i, w) - at.dx).abs() < (_x(best, w) - at.dx).abs()) best = i;
    }
    return best;
  }

  /// The vertical position of a value, as [paint] draws it.
  double Function(double) _y(Size size) {
    final h = size.height - _top - _bottom;
    final (lo, hi) = _bounds;
    return (v) => _top + h * (1 - (v - lo) / (hi - lo));
  }

  void _text(Canvas c, String s, Offset at, {bool centered = false}) {
    final tp = TextPainter(
      text: TextSpan(
        text: s,
        style: TextStyle(fontSize: 11, color: palette.hint),
      ),
      textDirection: TextDirection.ltr,
    )..layout();
    tp.paint(c, centered ? Offset(at.dx - tp.width / 2, at.dy) : at);
  }

  @override
  void paint(Canvas canvas, Size size) {
    final w = size.width - _left - _right;
    final h = size.height - _top - _bottom;
    final (lo, hi) = _bounds;
    final y = _y(size);

    final band = metric.band;
    if (band != null) {
      canvas.drawRRect(
        RRect.fromLTRBR(
          _left,
          y(band.$2),
          _left + w,
          y(band.$1),
          const Radius.circular(6),
        ),
        Paint()..color = palette.primarySoft,
      );
    }

    final grid = Paint()
      ..color = palette.border
      ..strokeWidth = 1;
    for (var i = 0; i <= 4; i++) {
      final v = lo + (hi - lo) * i / 4;
      canvas.drawLine(Offset(_left, y(v)), Offset(_left + w, y(v)), grid);
      final label = hi - lo < 10 ? v.toStringAsFixed(1) : '${v.round()}';
      _text(canvas, label, Offset(0, y(v) - 7));
    }

    // the period's first, middle and last dates along the bottom (fixed places, so
    // they never overlap however few days have records)
    final span = calendarDay(to) - calendarDay(from);
    for (final ago in {0, span ~/ 2, span}) {
      final day = DateTime(from.year, from.month, from.day + ago);
      _text(
        canvas,
        dateLabel(day),
        Offset(_xDay(day, w), size.height - 18),
        centered: true,
      );
    }

    final color = palette.primaryBright;
    if (metric.style == TrendStyle.bars) {
      final slot = w / (span + 1);
      final bw = math.max(2.0, math.min(22.0, slot * .62));
      for (var i = 0; i < points.length; i++) {
        final x = _x(i, w);
        final on = selected == null || selected == i;
        canvas.drawRRect(
          RRect.fromLTRBAndCorners(
            x - bw / 2,
            y(points[i].value),
            x + bw / 2,
            y(lo),
            topLeft: const Radius.circular(4),
            topRight: const Radius.circular(4),
          ),
          Paint()..color = on ? color : color.withAlpha(90),
        );
      }
    } else {
      if (points.length > 1) {
        final line = Path()..moveTo(_x(0, w), y(points.first.value));
        for (var i = 1; i < points.length; i++) {
          line.lineTo(_x(i, w), y(points[i].value));
        }
        final area = Path.from(line)
          ..lineTo(_x(points.length - 1, w), y(lo))
          ..lineTo(_x(0, w), y(lo))
          ..close();
        canvas.drawPath(
          area,
          Paint()
            ..shader = LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              colors: [color.withAlpha(60), color.withAlpha(0)],
            ).createShader(Rect.fromLTRB(_left, _top, _left + w, _top + h)),
        );
        canvas.drawPath(
          line,
          Paint()
            ..color = color
            ..style = PaintingStyle.stroke
            ..strokeWidth = 3
            ..strokeCap = StrokeCap.round
            ..strokeJoin = StrokeJoin.round,
        );
      }
      // dots when points are sparse (lab results, weigh-ins), plus the latest one
      final dots = points.length <= 31;
      for (var i = 0; i < points.length; i++) {
        if (!dots && i != points.length - 1) continue;
        final c = Offset(_x(i, w), y(points[i].value));
        canvas.drawCircle(c, 5.5, Paint()..color = palette.surface);
        canvas.drawCircle(c, 3.5, Paint()..color = color);
      }
    }

    final s = selected;
    if (s != null && s < points.length) {
      final x = _x(s, w);
      canvas.drawLine(
        Offset(x, _top),
        Offset(x, _top + h),
        Paint()
          ..color = palette.primary.withAlpha(120)
          ..strokeWidth = 1.5,
      );
      final c = Offset(x, y(points[s].value));
      canvas.drawCircle(c, 8, Paint()..color = palette.surface);
      canvas.drawCircle(c, 5.5, Paint()..color = palette.primary);
    }
  }

  @override
  bool shouldRepaint(_TrendPainter old) =>
      old.points != points ||
      old.from != from ||
      old.to != to ||
      old.metric != metric ||
      old.selected != selected ||
      old.palette != palette;
}
