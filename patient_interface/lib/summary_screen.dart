import 'dart:async';
import 'package:flutter/foundation.dart' show listEquals;
import 'package:flutter/material.dart';
import 'notifications_screen.dart';
import 'app_state.dart';
import 'caregiver_screen.dart' show sendEmergency;
import 'common.dart';
import 'health_trends.dart';
import 'l10n.dart';
import 'models.dart';
import 'next_plan.dart';
import 'scale_screen.dart';
import 'sensor_screen.dart' show mmss, sensorPill, sensorStatus;
import 'theme.dart';
import 'weight.dart';
import 'weight_history_screen.dart';

/// Summary numbers derived from the readings. Every field is null when there's no data.
class GlucoseStats {
  GlucoseStats(List<Offset> points) : count = points.length {
    if (points.isEmpty) return;
    final v = points.map((p) => p.dy).toList();
    average = v.reduce((a, b) => a + b) / v.length;
    highest = v.reduce((a, b) => a > b ? a : b);
    lowest = v.reduce((a, b) => a < b ? a : b);
    low = 100 * v.where((x) => x < kTargetLow).length / v.length;
    high = 100 * v.where((x) => x > kTargetHigh).length / v.length;
    inRange = 100 - low! - high!;
    ehba1c = (average! + 46.7) / 28.7; // ADAG estimate from average glucose
  }

  /// The numbers of a period's readings. The estimated HbA1c is left out (null) unless
  /// the readings were taken on at least [kEhba1cMinDays] different days.
  factory GlucoseStats.ofPeriod(List<GlucoseReading> readings) {
    final s = GlucoseStats([for (final r in readings) Offset(0, r.value)]);
    final days = {for (final r in readings) calendarDay(r.at)}.length;
    if (days < kEhba1cMinDays) s.ehba1c = null;
    return s;
  }

  final int count;
  double? average, highest, lowest, low, inRange, high, ehba1c;

  static String fmt(double? v, {int digits = 0}) =>
      v == null ? '--' : v.toStringAsFixed(digits);
}

/// The estimated HbA1c needs readings on at least this many different days.
const kEhba1cMinDays = 14;

/// The readings taken on the local days [from] to [to] (both included), oldest first.
List<GlucoseReading> readingsOfDays(
  Iterable<GlucoseReading> all,
  DateTime from,
  DateTime to,
) {
  final first = calendarDay(from), last = calendarDay(to);
  return [
    for (final r in all)
      if (calendarDay(r.at) >= first && calendarDay(r.at) <= last) r,
  ]..sort((a, b) => a.at.compareTo(b.at));
}

/// One day's readings as the glucose chart draws them: Offset(hour of day 0-24, mg/dL).
List<Offset> dayCurve(List<GlucoseReading> readings) => [
  for (final r in readings) Offset(r.at.hour + r.at.minute / 60, r.value),
];

class SummaryScreen extends StatefulWidget {
  const SummaryScreen({
    super.key,
    required this.onNavigate,
    this.now = DateTime.now,
  });

  /// Switches the bottom-nav tab (0 Sensor, 1 Summary, ...).
  final ValueChanged<int> onNavigate;

  /// The current time; tests pass their own clock.
  final DateTime Function() now;

  @override
  State<SummaryScreen> createState() => _SummaryScreenState();
}

class _SummaryScreenState extends State<SummaryScreen> {
  static const _ranges = [1, 7, 14, 30, 90];

  int _range = 0;

  /// The day the patient picked; null follows today, also after midnight.
  DateTime? _picked;

  /// The start of the last period whose older readings were asked for.
  DateTime? _asked;
  Timer? _midnight;

  DateTime get _today {
    final n = widget.now();
    return DateTime(n.year, n.month, n.day);
  }

  DateTime get _date => _picked ?? _today;

  bool get _isToday => _date == _today;

  @override
  void initState() {
    super.initState();
    _scheduleMidnight();
  }

  @override
  void dispose() {
    _midnight?.cancel();
    super.dispose();
  }

  /// Rebuilds just after midnight, so "today" moves on while the app stays open.
  void _scheduleMidnight() {
    final n = widget.now();
    final next = DateTime(n.year, n.month, n.day + 1);
    _midnight = Timer(next.difference(n) + const Duration(seconds: 1), () {
      if (!mounted) return;
      setState(() {});
      _scheduleMidnight();
    });
  }

  /// Loads the readings of an older period than the loaded one. Until then its numbers
  /// stay "--"; a failure shows the error snackbar.
  void _loadOlder(GlucoseTrendData trend, DateTime from) {
    if (!trend.loaded || _asked == from) return;
    _asked = from;
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      try {
        await trend.ensureFrom(from);
      } catch (e) {
        if (mounted) showSnack(context, errorText(context, e));
      }
    });
  }

  String get _label {
    final loc = MaterialLocalizations.of(context);
    final n = _ranges[_range];
    final end = _isToday ? context.tr('today') : loc.formatShortMonthDay(_date);
    if (n == 1) return end;
    final start = DateTime(_date.year, _date.month, _date.day - (n - 1));
    return '${loc.formatShortMonthDay(start)} – $end';
  }

  void _shift(int dir) {
    final n = _ranges[_range];
    final next = DateTime(_date.year, _date.month, _date.day + dir * n);
    setState(() => _picked = next.isBefore(_today) ? next : null);
  }

  Future<void> _pickDate() async {
    final d = await showDatePicker(
      context: context,
      initialDate: _date,
      firstDate: DateTime(2020),
      lastDate: _today,
    );
    if (d == null) return;
    final day = DateTime(d.year, d.month, d.day);
    setState(() => _picked = day.isBefore(_today) ? day : null);
  }

  void _soon() => showSnack(context, context.tr('not_available'));

  /// The selected day's chart points, or none until that day is loaded.
  static List<Offset> _curvePoints(GlucoseTrendData trend, DateTime day) =>
      trend.covers(day)
      ? dayCurve(readingsOfDays(trend.readings, day, day))
      : const [];

  void _expandChart() {
    final day = _date;
    Navigator.of(context).push(
      MaterialPageRoute(
        fullscreenDialog: true,
        builder: (ctx) => Scaffold(
          appBar: pageBar(ctx, ctx.tr('glucose_curve')),
          body: SafeArea(
            child: Padding(
              padding: const EdgeInsets.all(Gap.lg),
              child: GlucoseChart(
                points: _curvePoints(AppScope.of<GlucoseTrendData>(ctx), day),
              ),
            ),
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final s = context.sensor;
    final trend = AppScope.of<GlucoseTrendData>(context);
    final date = _date;
    final from = DateTime(
      date.year,
      date.month,
      date.day - (_ranges[_range] - 1),
    );
    // Numbers only for a fully loaded period: never old or partial ones under a new selection.
    if (!trend.covers(from)) _loadOlder(trend, from);
    final stats = trend.covers(from)
        ? GlucoseStats.ofPeriod(readingsOfDays(trend.readings, from, date))
        : GlucoseStats(const []);
    final points = _curvePoints(trend, date);
    final dayStats = trend.covers(date) ? GlucoseStats(points) : null;
    final hour = DateTime.now().hour;
    final greeting = hour < 12
        ? 'greet_morning'
        : hour < 18
        ? 'greet_afternoon'
        : 'greet_evening';
    return SafeArea(
      child: ListView(
        padding: const EdgeInsets.fromLTRB(Gap.page, Gap.md, Gap.page, Gap.xl),
        children: [
          PageHeader(
            context.tr(greeting),
            subtitle: context.tr('summary_subtitle'),
            leading: const BrandMark(),
          ),
          _hero(s),
          _quickAccess(s),
          const NextPlanCard(),
          PillTabs(
            labels: [for (final n in _ranges) context.tr('range_$n')],
            index: _range,
            onChanged: (i) => setState(() => _range = i),
          ),
          _dateRow(),
          _overview(stats),
          const HealthTrendsCard(),
          _curve(points, dayStats),
          _logs(),
          _weight(),
        ],
      ),
    );
  }

  Widget _dateRow() => Padding(
    padding: const EdgeInsets.symmetric(vertical: Gap.sm),
    child: Row(
      children: [
        IconButton(
          tooltip: context.tr('prev_period'),
          onPressed: () => _shift(-1),
          icon: const Icon(Icons.chevron_left_rounded, size: 28),
        ),
        Expanded(
          child: Center(
            child: TextButton.icon(
              onPressed: _pickDate,
              style: TextButton.styleFrom(foregroundColor: context.palette.ink),
              icon: Icon(
                Icons.calendar_today_rounded,
                size: 18,
                color: context.palette.primary,
              ),
              label: Text(
                _label,
                style: const TextStyle(
                  fontSize: 16,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
          ),
        ),
        IconButton(
          tooltip: context.tr('next_period'),
          onPressed: _isToday ? null : () => _shift(1),
          icon: const Icon(Icons.chevron_right_rounded, size: 28),
        ),
      ],
    ),
  );

  // ---------- quick access: meals, sensor, alerts ----------
  Widget _quickAccess(SensorSession s) => Padding(
    padding: const EdgeInsets.only(bottom: Gap.sm),
    child: SettingsGroup(context.tr('quick_access'), [
      SettingsTile(
        Icons.restaurant_rounded,
        context.tr('todays_meals'),
        value: context.tr('n_analyzed', {'n': context.meals.today.length}),
        onTap: () => widget.onNavigate(2),
      ),
      SettingsTile(
        Icons.sensors_rounded,
        kSensorName,
        value: context.tr(sensorStatus(s, context.palette).$1),
        onTap: () => widget.onNavigate(0),
      ),
      SettingsTile(
        Icons.notifications_none_rounded,
        context.tr('alerts_title'),
        value: context.inbox.unread > 0
            ? context.tr('n_new', {'n': context.inbox.unread})
            : null,
        onTap: () => Navigator.of(
          context,
        ).push(MaterialPageRoute(builder: (_) => const NotificationsScreen())),
      ),
      SettingsTile(
        Icons.sos_rounded,
        context.tr('sos_title'),
        onTap: () => sendEmergency(context),
      ),
    ]),
  );

  // ---------- hero: latest reading ----------
  Widget _hero(SensorSession s) {
    final p = context.palette;
    final latest = s.latest;
    final level = latest == null ? null : GlucoseLevel.of(latest.dy);
    const soft = Color(0xD9FFFFFF);
    final message = !s.paired
        ? context.tr('hero_connect')
        : s.warming
        ? context.tr('hero_warming', {'time': mmss(s.remaining)})
        : latest == null
        ? context.tr('hero_waiting')
        : null;
    return AppCard(
      gradient: p.hero,
      padding: const EdgeInsets.all(Gap.xl + 2),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          TitleWithPill(
            context.tr('latest_reading'),
            const TextStyle(
              color: soft,
              fontSize: 15,
              fontWeight: FontWeight.w500,
            ),
            sensorPill(context, onDark: true),
          ),
          const SizedBox(height: Gap.md),
          LayoutBuilder(
            builder: (context, box) => valueText(
              context,
              box.maxWidth,
              latest == null ? '--' : '${latest.dy.round()}',
              context.text.displaySmall!.copyWith(
                color: Colors.white,
                fontSize: 56,
              ),
              'mg/dL',
              const TextStyle(fontSize: 17, color: soft),
              gap: '  ',
            ),
          ),
          if (level != null) ...[
            const SizedBox(height: Gap.sm),
            StatusPill(
              context.tr(level.labelKey),
              level.color(p),
              icon: level.icon,
              onDark: true,
            ),
          ],
          if (message != null) ...[
            const SizedBox(height: Gap.sm),
            Text(
              message,
              style: const TextStyle(color: soft, fontSize: 15, height: 1.4),
            ),
          ],
          const SizedBox(height: Gap.lg + 2),
          FilledButton(
            onPressed: () => widget.onNavigate(0),
            style: FilledButton.styleFrom(
              backgroundColor: Colors.white,
              foregroundColor: p.heroEnd,
              minimumSize: const Size.fromHeight(52),
              shape: const StadiumBorder(),
              textStyle: const TextStyle(
                fontFamily: kSystemFont,
                fontSize: 16,
                fontWeight: FontWeight.w700,
              ),
            ),
            child: Text(
              context.tr(s.paired ? 'view_sensor' : 'connect_sensor'),
            ),
          ),
        ],
      ),
    );
  }

  // ---------- time in range + stats ----------
  Widget _overview(GlucoseStats st) {
    final p = context.palette;
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SectionTitle(
            context.tr('time_in_range'),
            subtitle: context.tr('target_note', {
              'low': kTargetLow,
              'high': kTargetHigh,
            }),
          ),
          const SizedBox(height: Gap.lg),
          TimeInRangeBar(low: st.low, inRange: st.inRange, high: st.high),
          const SizedBox(height: Gap.md + 2),
          LayoutBuilder(
            builder: (context, box) {
              final legends = [
                _Legend(
                  context.tr('low'),
                  st.low,
                  p.critical,
                  Icons.south_rounded,
                ),
                _Legend(
                  context.tr('in_range'),
                  st.inRange,
                  p.normal,
                  Icons.check_circle_rounded,
                ),
                _Legend(
                  context.tr('high'),
                  st.high,
                  p.caution,
                  Icons.north_rounded,
                ),
              ];
              return legends.every((l) => l.fits(context, box.maxWidth / 3))
                  ? Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [for (final l in legends) Expanded(child: l)],
                    )
                  : Column(spacing: Gap.sm, children: legends);
            },
          ),
          const SizedBox(height: Gap.xl),
          StatTiles([
            StatTile(
              context.tr('ehba1c'),
              Icons.bloodtype_outlined,
              value: GlucoseStats.fmt(st.ehba1c, digits: 1),
              unit: '%',
            ),
            StatTile(
              context.tr('average'),
              Icons.functions_rounded,
              value: GlucoseStats.fmt(st.average),
              unit: 'mg/dL',
            ),
            StatTile(
              context.tr('highest'),
              Icons.arrow_upward_rounded,
              value: GlucoseStats.fmt(st.highest),
              unit: 'mg/dL',
            ),
            StatTile(
              context.tr('lowest'),
              Icons.arrow_downward_rounded,
              value: GlucoseStats.fmt(st.lowest),
              unit: 'mg/dL',
            ),
          ]),
        ],
      ),
    );
  }

  // ---------- curve ----------
  /// The selected day: [st] is null (shown as "--") until that day is loaded.
  Widget _curve(List<Offset> points, GlucoseStats? st) => AppCard(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SectionTitle(
          context.tr('glucose_curve'),
          action: context.tr('expand'),
          onAction: _expandChart,
        ),
        const SizedBox(height: Gap.md),
        StatRow([
          Stat(
            context.tr('readings'),
            value: st == null ? '--' : '${st.count}',
            compact: true,
          ),
          Stat(
            context.tr('in_range'),
            value: GlucoseStats.fmt(st?.inRange),
            unit: '%',
            compact: true,
          ),
          Stat(
            context.tr('lowest'),
            value: GlucoseStats.fmt(st?.lowest),
            unit: 'mg/dL',
            compact: true,
          ),
        ]),
        const SizedBox(height: Gap.lg),
        SizedBox(height: 220, child: GlucoseChart(points: points)),
      ],
    ),
  );

  // ---------- daily logs: Carbohydrate, Insulin, Medication ----------
  Widget _logs() => AppCard(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SectionTitle(
          context.tr('daily_logs'),
          action: context.tr('more'),
          onAction: _soon,
        ),
        const SizedBox(height: Gap.xs),
        _logRow(
          'carbs',
          Icons.restaurant_rounded,
          detail: _carbsToday(),
          onAdd: () => widget.onNavigate(2), // carbs come from meal analysis
        ),
        const Divider(),
        _logRow('insulin', Icons.vaccines_rounded),
        const Divider(),
        _logRow('medication', Icons.medication_rounded),
      ],
    ),
  );

  String? _carbsToday() {
    final today = context.meals.today;
    if (today.isEmpty) return null;
    final g = today.fold<double>(0, (s, e) => s + e.analysis.carbs);
    return context.tr('carbs_from_meals', {'g': g.round(), 'n': today.length});
  }

  Widget _logRow(
    String key,
    IconData icon, {
    String? detail,
    VoidCallback? onAdd,
  }) {
    final p = context.palette;
    final label = context.tr(key), text = detail ?? context.tr('no_entries');
    final labelStyle = context.text.bodyLarge!.copyWith(
      fontWeight: FontWeight.w600,
    );
    final textStyle = context.text.bodyMedium;
    const iconSize = 42.0, iconGap = Gap.md + 2;
    final circle = IconCircle(icon, size: iconSize);
    final add = IconButton(
      tooltip: context.tr('add_entry', {'item': label}),
      onPressed: onAdd ?? _soon,
      style: IconButton.styleFrom(
        backgroundColor: p.primarySoft,
        foregroundColor: p.primary,
      ),
      icon: const Icon(Icons.add_rounded),
    );
    final texts = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: labelStyle),
        GluedText(text, style: textStyle),
      ],
    );
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: Gap.md),
      // the texts go under the icon and the button when a word would not fit between them
      child: LayoutBuilder(
        builder: (context, box) {
          final room =
              box.maxWidth - iconSize - iconGap - kMinInteractiveDimension;
          return wordsFit(context, room, [
                (label, labelStyle),
                (text, textStyle),
              ])
              ? Row(
                  children: [
                    circle,
                    const SizedBox(width: iconGap),
                    Expanded(child: texts),
                    add,
                  ],
                )
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(children: [circle, const Spacer(), add]),
                    const SizedBox(height: Gap.xs),
                    texts,
                  ],
                );
        },
      ),
    );
  }

  // ---------- weight: the latest weigh-in (scale or manual) ----------
  void _open(Widget page) =>
      Navigator.of(context).push(MaterialPageRoute(builder: (_) => page));

  Widget _weight() {
    final w = context.weights;
    final latest = w.latest;
    final signed = changeText(weightChange(latest, w.previous));
    // in Arabic the sign would go to the other side of the number: "0.15+"
    final change =
        signed != null && Directionality.of(context) == TextDirection.rtl
        ? '\u2066$signed\u2069'
        : signed;
    final bmi = latest?.bmi;
    final String caption;
    if (latest != null) {
      caption = context.tr('weight_measured', {
        'time': dateTimeLabel(context, latest.at),
        'source': context.tr('source_${latest.source}'),
      });
    } else if (w.error != null) {
      caption = context.tr('weight_error');
    } else {
      caption = w.loaded
          ? context.tr('weight_none_yet')
          : context.tr('loading');
    }
    return AppCard(
      key: const ValueKey('weight-card'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SectionTitle(
            context.tr('weight'),
            action: context.tr('weight_history'),
            onAction: () => _open(const WeightHistoryScreen()),
          ),
          const SizedBox(height: Gap.lg),
          StatRow([
            Stat(
              context.tr('current'),
              value: latest == null ? '--' : kgText(latest.kg),
              unit: 'kg',
            ),
            Stat(context.tr('change'), value: change ?? '--', unit: 'kg'),
          ]),
          const SizedBox(height: Gap.lg),
          StatRow([
            Stat(
              context.tr('bmi'),
              value: bmi == null ? '--' : bmi.toStringAsFixed(1),
            ),
            Stat(
              context.tr('height'),
              value: latest?.heightCm == null
                  ? '--'
                  : cmText(latest!.heightCm!),
              unit: 'cm',
            ),
          ]),
          const SizedBox(height: Gap.md),
          GluedText(caption, style: context.text.bodyMedium),
          if (w.error != null && latest == null)
            TextButton.icon(
              onPressed: w.loading ? null : w.retry,
              icon: const Icon(Icons.refresh_rounded),
              label: Text(context.tr('retry')),
            ),
          const SizedBox(height: Gap.lg),
          SoftButton(
            context.tr('weigh_in'),
            icon: Icons.monitor_weight_rounded,
            onPressed: () => _open(const ScaleScreen()),
          ),
          const SizedBox(height: Gap.sm),
          Center(
            child: TextButton.icon(
              onPressed: () => showManualWeightSheet(context),
              icon: const Icon(Icons.edit_outlined),
              label: Text(context.tr('enter_weight')),
            ),
          ),
        ],
      ),
    );
  }
}

// ---------- time-in-range bar ----------
class TimeInRangeBar extends StatelessWidget {
  const TimeInRangeBar({super.key, this.low, this.inRange, this.high});

  /// Percentages (0–100). Leave null until you have data.
  final double? low, inRange, high;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final l = low, m = inRange, h = high;
    final segments = (l != null && m != null && h != null)
        ? [
            (l, p.critical),
            (m, p.normal),
            (h, p.caution),
          ].where((s) => s.$1 > 0).toList()
        : <(double, Color)>[];
    return ClipRRect(
      borderRadius: BorderRadius.circular(8),
      child: SizedBox(
        height: 14,
        child: segments.isEmpty
            ? ColoredBox(color: p.border, child: const SizedBox.expand())
            : Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  for (final (v, c) in segments)
                    Expanded(
                      flex: (v * 10).round().clamp(1, 1000),
                      child: ColoredBox(color: c),
                    ),
                ],
              ),
      ),
    );
  }
}

class _Legend extends StatelessWidget {
  const _Legend(this.label, this.percent, this.color, this.icon);
  final String label;
  final double? percent;
  final Color color;
  final IconData icon;

  static const _iconSize = 16.0, _iconGap = 6.0;

  String get _value => '${GlucoseStats.fmt(percent)}%';

  /// Whether no word of the label, nor the number, is split in [width].
  bool fits(BuildContext context, double width) => wordsFit(
    context,
    width - _iconSize - _iconGap,
    [(label, context.text.labelSmall), (_value, context.text.titleMedium)],
  );

  @override
  Widget build(BuildContext context) => Row(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Icon(icon, size: _iconSize, color: color),
      const SizedBox(width: _iconGap),
      Expanded(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(label, style: context.text.labelSmall),
            Text(_value, style: context.text.titleMedium),
          ],
        ),
      ),
    ],
  );
}

// ---------- glucose chart ----------
class GlucoseChart extends StatelessWidget {
  const GlucoseChart({super.key, required this.points});

  /// Offset(hourOfDay 0-24, glucose mg/dL)
  final List<Offset> points;

  @override
  Widget build(BuildContext context) => Semantics(
    label: context.tr('chart_semantics', {'n': points.length}),
    child: CustomPaint(
      size: Size.infinite,
      painter: _ChartPainter(
        points: points,
        palette: context.palette,
        hourLabels: [
          for (final h in [0, 6, 12, 18, 0]) context.tr('h_$h'),
        ],
        emptyLabel: context.tr('chart_empty'),
      ),
    ),
  );
}

class _ChartPainter extends CustomPainter {
  _ChartPainter({
    required this.points,
    required this.palette,
    required this.hourLabels,
    required this.emptyLabel,
  });
  final List<Offset> points;
  final AppPalette palette;
  final List<String> hourLabels;
  final String emptyLabel;

  static const _yMax = 300.0;

  void _text(
    Canvas c,
    String s,
    Offset at, {
    bool centered = false,
    double size = 11.5,
    Color? color,
  }) {
    final tp = TextPainter(
      text: TextSpan(
        text: s,
        style: TextStyle(fontSize: size, color: color ?? palette.hint),
      ),
      textDirection: TextDirection.ltr,
    )..layout();
    tp.paint(c, centered ? Offset(at.dx - tp.width / 2, at.dy) : at);
  }

  @override
  void paint(Canvas canvas, Size size) {
    const left = 34.0, right = 20.0, top = 8.0, bottom = 26.0;
    final w = size.width - left - right;
    final h = size.height - top - bottom;
    double y(num v) =>
        top +
        h *
            (1 -
                v.clamp(0, _yMax) /
                    _yMax); // off-scale values stick to the edge
    double x(num hr) => left + w * hr.clamp(0, 24) / 24;

    // target range band
    canvas.drawRRect(
      RRect.fromLTRBR(
        left,
        y(kTargetHigh),
        left + w,
        y(kTargetLow),
        const Radius.circular(6),
      ),
      Paint()..color = palette.primarySoft,
    );

    final grid = Paint()
      ..color = palette.border
      ..strokeWidth = 1;
    for (final v in [0, 100, 200, 300]) {
      canvas.drawLine(Offset(left, y(v)), Offset(left + w, y(v)), grid);
      _text(canvas, '$v', Offset(0, y(v) - 7));
    }

    for (var i = 0; i < hourLabels.length; i++) {
      _text(
        canvas,
        hourLabels[i],
        Offset(x(i * 6), size.height - 18),
        centered: true,
      );
    }

    if (points.isEmpty) {
      _text(
        canvas,
        emptyLabel,
        Offset(left + w / 2, y(150) - 8),
        centered: true,
        size: 14,
        color: palette.muted,
      );
      return;
    }
    final sorted = [...points]..sort((a, b) => a.dx.compareTo(b.dx));
    if (sorted.length > 1) {
      final line = Path()..moveTo(x(sorted.first.dx), y(sorted.first.dy));
      for (final p in sorted.skip(1)) {
        line.lineTo(x(p.dx), y(p.dy));
      }
      final area = Path.from(line)
        ..lineTo(x(sorted.last.dx), y(0))
        ..lineTo(x(sorted.first.dx), y(0))
        ..close();
      canvas.drawPath(
        area,
        Paint()
          ..shader = LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: [
              palette.primaryBright.withAlpha(70),
              palette.primaryBright.withAlpha(0),
            ],
          ).createShader(Rect.fromLTRB(left, top, left + w, top + h)),
      );
      canvas.drawPath(
        line,
        Paint()
          ..color = palette.primaryBright
          ..style = PaintingStyle.stroke
          ..strokeWidth = 3
          ..strokeCap = StrokeCap.round
          ..strokeJoin = StrokeJoin.round,
      );
    }
    // latest point (also covers a single reading)
    final last = Offset(x(sorted.last.dx), y(sorted.last.dy));
    canvas.drawCircle(last, 7, Paint()..color = palette.surface);
    canvas.drawCircle(last, 4.5, Paint()..color = palette.primaryBright);
  }

  @override
  bool shouldRepaint(_ChartPainter old) =>
      !listEquals(old.points, points) ||
      old.palette != palette ||
      old.emptyLabel != emptyLabel ||
      !listEquals(old.hourLabels, hourLabels);
}
