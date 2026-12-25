import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'app_error.dart';
import 'l10n.dart';
import 'theme.dart';
import 'weight.dart' show kScaleName;

/// Change these once to rebrand the whole UI.
const kAppName = 'DMS';
const kSensorName = 'Dexcom G7';
const kAppVersion = '1.0.0';

/// Glucose target range in mg/dL, used by the charts, time in range and level labels.
const kTargetLow = 70, kTargetHigh = 180;

/// Glucose bands. Colour is always shown together with [icon] and a text label.
enum GlucoseLevel {
  veryLow(Icons.keyboard_double_arrow_down_rounded),
  low(Icons.south_rounded),
  inRange(Icons.check_circle_rounded),
  high(Icons.north_rounded),
  veryHigh(Icons.keyboard_double_arrow_up_rounded);

  const GlucoseLevel(this.icon);
  final IconData icon;

  static GlucoseLevel of(double mgdl) => mgdl < 54
      ? veryLow
      : mgdl < kTargetLow
      ? low
      : mgdl <= kTargetHigh
      ? inRange
      : mgdl <= 250
      ? high
      : veryHigh;

  Color color(AppPalette p) => switch (this) {
    veryLow => p.critical,
    low || veryHigh => p.elevated,
    inRange => p.normal,
    high => p.caution,
  };

  String get labelKey => 'level_$name';
}

const _noBreakSpace = '\u00a0', _wordJoiner = '\u2060';

final _joins = <(RegExp, String Function(Match))>[
  // the unit itself, and a range of numbers
  (RegExp('mg/dL'), (_) => 'mg/${_wordJoiner}dL'),
  (RegExp(r'(\d)–(?=\d)'), (m) => '${m[1]}–$_wordJoiner'),
  // a number and its unit
  (
    RegExp(
      r'(\d) (?=(mg|mcg|g|kg|kcal|ml|mL|cm|units?|وحدة|غ|سعرة)(?![\p{L}\p{M}]))',
      unicode: true,
    ),
    (m) => '${m[1]}$_noBreakSpace',
  ),
  // a time and its AM or PM
  (
    RegExp(
      r'(:[0-9٠-٩]{2})\s(?=([AaPp]\.?[Mm]|[صم])(?![\p{L}\p{M}]))',
      unicode: true,
    ),
    (m) => '${m[1]}$_noBreakSpace',
  ),
  // the last, short word of a product name
  for (final name in [kScaleName, kSensorName])
    (
      RegExp(RegExp.escape(name)),
      (_) => name.replaceFirst(' ', _noBreakSpace, name.lastIndexOf(' ')),
    ),
];

/// [text] with characters that keep a number with its unit ("161 cm", "mg/dL") and a time with its
/// AM or PM on one line. Only for drawing: never store it, send it or compare with it.
String glued(String text) =>
    _joins.fold(text, (s, j) => s.replaceAllMapped(j.$1, j.$2));

/// The style a [Text] with [style] is drawn in.
TextStyle _fullStyle(BuildContext context, TextStyle? style) {
  final full = DefaultTextStyle.of(context).style.merge(style);
  return MediaQuery.boldTextOf(context)
      ? full.merge(const TextStyle(fontWeight: FontWeight.bold))
      : full;
}

final _invisible = RegExp('[\u200b$_wordJoiner]');

/// [text] in [style], without the letter spacing after its invisible characters.
TextSpan _span(String text, TextStyle style) {
  if (!text.contains(_invisible)) return TextSpan(text: text, style: style);
  final parts = <TextSpan>[];
  text.splitMapJoin(
    _invisible,
    onMatch: (m) {
      parts.add(TextSpan(text: m[0], style: const TextStyle(letterSpacing: 0)));
      return '';
    },
    onNonMatch: (s) {
      if (s.isNotEmpty) parts.add(TextSpan(text: s));
      return '';
    },
  );
  return TextSpan(style: style, children: parts);
}

/// A [Text] drawn as [glued], or as [drawn]. Its [data], and what a screen reader says, stay as
/// given.
class GluedText extends Text {
  const GluedText(
    super.data, {
    super.key,
    super.style,
    super.textAlign,
    this.drawn,
  });

  /// [data] with its own invisible characters.
  final String? drawn;

  @override
  Widget build(BuildContext context) {
    final text = drawn ?? glued(data!);
    if (text == data) return super.build(context);
    final around = DefaultTextStyle.of(context);
    return Semantics(
      label: data,
      textDirection: Directionality.of(context),
      child: ExcludeSemantics(
        child: RichText(
          text: _span(text, _fullStyle(context, style)),
          textAlign: textAlign ?? around.textAlign ?? TextAlign.start,
          textScaler: MediaQuery.textScalerOf(context),
          maxLines: around.maxLines,
          overflow: around.overflow,
          softWrap: around.softWrap,
        ),
      ),
    );
  }
}

/// The room [text] needs in [style] at the system text size: [word] for its longest word, [line]
/// to stay on one line, [height] when it wraps in [maxWidth]. Measured, so it is right for every
/// language, font and text size. In less room than [word] a word would be broken in the middle.
({double word, double line, double height}) textRoom(
  BuildContext context,
  String text,
  TextStyle? style, {
  double maxWidth = double.infinity,
  TextScaler? scaler,
}) {
  final painter = TextPainter(
    text: _span(glued(text), _fullStyle(context, style)),
    textDirection: Directionality.of(context),
    textScaler: scaler ?? MediaQuery.textScalerOf(context),
    locale: Localizations.maybeLocaleOf(context),
  )..layout(maxWidth: maxWidth);
  final room = (
    word: painter.minIntrinsicWidth,
    line: painter.maxIntrinsicWidth,
    height: painter.height,
  );
  painter.dispose();
  return room;
}

/// Whether the longest word of every one of [texts] fits in [width].
bool wordsFit(
  BuildContext context,
  double width,
  Iterable<(String, TextStyle?)> texts,
) => texts.every((t) => textRoom(context, t.$1, t.$2).word <= width);

/// The width of [value] with its [unit] behind it on one line.
double valueLine(
  BuildContext context,
  String value,
  TextStyle? style,
  String? unit,
  TextStyle? unitStyle, {
  String gap = ' ',
}) =>
    textRoom(context, value, style).line +
    (unit == null ? 0 : textRoom(context, '$gap$unit', unitStyle).line);

/// The width [value] and [unit] need when each has a line of its own.
double valueRoom(
  BuildContext context,
  String value,
  TextStyle? style,
  String? unit,
  TextStyle? unitStyle,
) => math.max(
  textRoom(context, value, style).line,
  unit == null ? 0 : textRoom(context, unit, unitStyle).line,
);

/// A number with its [unit] behind it, or under it when both do not fit on one line of [width].
/// So neither is ever split: 118 must not read as 11 and 8.
Widget valueText(
  BuildContext context,
  double width,
  String value,
  TextStyle? style,
  String? unit,
  TextStyle? unitStyle, {
  String gap = ' ',
}) {
  final line = valueLine(context, value, style, unit, unitStyle, gap: gap);
  return Text.rich(
    TextSpan(
      children: [
        TextSpan(text: value, style: style),
        if (unit != null)
          TextSpan(
            text: '${line <= width ? gap : '\n'}$unit',
            style: unitStyle,
          ),
      ],
    ),
  );
}

/// Rounded surface with a hairline border and a soft shadow. Pass [gradient] for a hero card.
class AppCard extends StatelessWidget {
  const AppCard({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(Gap.xl),
    this.margin = const EdgeInsets.only(bottom: Gap.lg),
    this.gradient,
    this.onTap,
  });
  final Widget child;
  final EdgeInsetsGeometry padding, margin;
  final Gradient? gradient;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final radius = BorderRadius.circular(Radii.lg);
    return Container(
      margin: margin,
      decoration: BoxDecoration(
        color: gradient == null ? p.surface : null,
        gradient: gradient,
        borderRadius: radius,
        border: gradient == null ? Border.all(color: p.border) : null,
        boxShadow: [
          BoxShadow(
            color: p.shadow,
            blurRadius: 20,
            offset: const Offset(0, 6),
          ),
        ],
      ),
      child: Material(
        type: MaterialType.transparency,
        borderRadius: radius,
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onTap,
          child: Padding(padding: padding, child: child),
        ),
      ),
    );
  }
}

/// Page title with an optional subtitle and trailing pill. When a word would not fit between them,
/// the pill goes under the title, and [leading] above it.
class PageHeader extends StatelessWidget {
  const PageHeader(
    this.title, {
    super.key,
    this.subtitle,
    this.trailing,
    this.leading,
  });
  final String title;
  final String? subtitle;
  final BrandMark? leading;
  final StatusPill? trailing;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: Gap.sm, bottom: Gap.xl),
    child: LayoutBuilder(
      builder: (context, box) {
        bool fits(double taken) => wordsFit(context, box.maxWidth - taken, [
          (title, context.text.headlineMedium),
          if (subtitle != null) (subtitle!, context.text.bodyMedium),
        ]);
        final lead = leading == null ? 0.0 : leading!.size + Gap.md;
        final pill = trailing == null
            ? 0.0
            : trailing!.lineWidth(context) + Gap.sm;
        final leadBeside = fits(lead);
        final pillBeside = leadBeside && fits(lead + pill);
        final text = Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (leading != null && !leadBeside) ...[
              leading!,
              const SizedBox(height: Gap.sm),
            ],
            Semantics(
              header: true,
              child: Text(title, style: context.text.headlineMedium),
            ),
            if (subtitle != null) ...[
              const SizedBox(height: 2),
              GluedText(subtitle!, style: context.text.bodyMedium),
            ],
            if (trailing != null && !pillBeside) ...[
              const SizedBox(height: Gap.sm),
              trailing!,
            ],
          ],
        );
        return Row(
          children: [
            if (leading != null && leadBeside) ...[
              leading!,
              const SizedBox(width: Gap.md),
            ],
            Expanded(child: text),
            if (trailing != null && pillBeside) ...[
              const SizedBox(width: Gap.sm),
              trailing!,
            ],
          ],
        );
      },
    ),
  );
}

/// Card or section title with an optional text button, which goes under the title when a word would
/// not fit beside it.
class SectionTitle extends StatelessWidget {
  const SectionTitle(
    this.title, {
    super.key,
    this.subtitle,
    this.action,
    this.onAction,
  });
  final String title;
  final String? subtitle, action;
  final VoidCallback? onAction;

  static const _actionStyle = TextStyle(
    fontFamily: kSystemFont,
    fontSize: 14,
    fontWeight: FontWeight.w600,
  );

  @override
  Widget build(BuildContext context) {
    final text = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Semantics(
          header: true,
          child: Text(title, style: context.text.titleMedium),
        ),
        if (subtitle != null)
          GluedText(subtitle!, style: context.text.labelSmall),
      ],
    );
    if (action == null) return Row(children: [Expanded(child: text)]);
    final button = TextButton(
      onPressed: onAction,
      style: TextButton.styleFrom(
        minimumSize: const Size(0, 40),
        padding: const EdgeInsets.symmetric(horizontal: Gap.md),
        textStyle: _actionStyle,
      ),
      child: Text(action!),
    );
    return LayoutBuilder(
      builder: (context, box) {
        final taken =
            textRoom(context, action!, _actionStyle).line + 2 * Gap.md;
        final beside = wordsFit(context, box.maxWidth - taken, [
          (title, context.text.titleMedium),
          if (subtitle != null) (subtitle!, context.text.labelSmall),
        ]);
        return beside
            ? Row(
                children: [
                  Expanded(child: text),
                  button,
                ],
              )
            : Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  text,
                  // in line with the title, not indented by the button's own padding
                  Transform.translate(
                    offset: Directionality.of(context) == TextDirection.rtl
                        ? const Offset(Gap.md, 0)
                        : const Offset(-Gap.md, 0),
                    child: button,
                  ),
                ],
              );
      },
    );
  }
}

/// The title of a card with a pill at the end, or under it when a word would not fit beside it.
class TitleWithPill extends StatelessWidget {
  const TitleWithPill(this.title, this.style, this.pill, {super.key});
  final String title;
  final TextStyle style;
  final StatusPill pill;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, box) {
      final text = Text(title, style: style);
      final room = box.maxWidth - pill.lineWidth(context);
      return wordsFit(context, room, [(title, style)])
          ? Row(
              children: [
                Expanded(child: text),
                pill,
              ],
            )
          : Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                text,
                const SizedBox(height: Gap.sm),
                pill,
              ],
            );
    },
  );
}

/// A row of a history list: a value with its details, and the time at the end. When these do not
/// fit beside each other, the details and the time go under the value.
class HistoryRow extends StatelessWidget {
  const HistoryRow({
    super.key,
    required this.icon,
    required this.value,
    required this.unit,
    required this.detail,
    required this.end,
    this.action,
    this.stacked = false,
  });
  final IconCircle icon;
  final String value, unit, detail;

  /// Puts the details and the time under the value even when they fit beside it, for a list whose
  /// other rows need that.
  final bool stacked;

  /// The time, and what else is said at the end of the row.
  final List<(String, TextStyle?)> end;

  /// A compact icon button.
  final Widget? action;

  static const _iconGap = Gap.md + 2, _actionWidth = 40.0;

  /// The space at the sides of the row.
  static const padding = Gap.lg;

  /// The width beside the icon and the action.
  double _top(double width) =>
      width -
      icon.size -
      _iconGap -
      (action == null ? 0 : Gap.xs + _actionWidth);

  /// What [_top] leaves beside the time.
  double _room(BuildContext context, double width) =>
      _top(width) -
      Gap.sm -
      end.map((e) => textRoom(context, e.$1, e.$2).line).reduce(math.max);

  /// Whether the value and the words of [detail] fit beside the time in a row of [width] (without
  /// its [padding]).
  bool fits(BuildContext context, double width, String detail) {
    final room = _room(context, width);
    return valueLine(
              context,
              value,
              context.text.titleLarge,
              unit,
              context.text.labelSmall,
            ) <=
            room &&
        wordsFit(context, room, [(detail, context.text.bodyMedium)]);
  }

  @override
  Widget build(BuildContext context) {
    final valueStyle = context.text.titleLarge;
    final unitStyle = context.text.labelSmall;
    final detailStyle = context.text.bodyMedium;
    return Padding(
      padding: const EdgeInsets.symmetric(
        horizontal: padding,
        vertical: Gap.md,
      ),
      child: LayoutBuilder(
        builder: (context, box) {
          Widget number(double width) =>
              valueText(context, width, value, valueStyle, unit, unitStyle);
          final details = GluedText(detail, style: detailStyle);
          final ends = [
            for (final (text, style) in end) GluedText(text, style: style),
          ];
          final top = _top(box.maxWidth), room = _room(context, box.maxWidth);
          // more than three short lines of details are easier to read over the full width
          bool shortDetail() =>
              textRoom(context, detail, detailStyle, maxWidth: room).height <
              3.5 * textRoom(context, detail, detailStyle).height;
          final beside =
              !stacked && fits(context, box.maxWidth, detail) && shortDetail();
          final row = Row(
            children: [
              icon,
              const SizedBox(width: _iconGap),
              Expanded(
                child: beside
                    ? Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [number(room), details],
                      )
                    : number(top),
              ),
              if (beside) ...[
                const SizedBox(width: Gap.sm),
                Column(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  spacing: Gap.xs,
                  children: ends,
                ),
              ],
              if (action != null) ...[const SizedBox(width: Gap.xs), action!],
            ],
          );
          if (beside) return row;
          return Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              row,
              const SizedBox(height: Gap.xs),
              details,
              const SizedBox(height: Gap.xs),
              Wrap(spacing: Gap.md, children: ends),
            ],
          );
        },
      ),
    );
  }
}

/// A label with a big value underneath ("--" until real data arrives).
class Stat extends StatelessWidget {
  const Stat(
    this.label, {
    super.key,
    this.value = '--',
    this.unit,
    this.compact = false,
  }) : _width = null,
       _labelHeight = 0;

  Stat._in(Stat s, this._width, this._labelHeight)
    : label = s.label,
      value = s.value,
      unit = s.unit,
      compact = s.compact,
      super(key: s.key);

  final String label;
  final String value;
  final String? unit;
  final bool compact;

  /// Set by [StatRow], which measures all its stats together.
  final double? _width;
  final double _labelHeight;

  TextStyle _valueStyle(BuildContext context) =>
      context.text.titleLarge!.copyWith(fontSize: compact ? 19 : 24);

  /// Whether no word or number has to be split in [width].
  bool fits(BuildContext context, double width) =>
      wordsFit(context, width, [(label, context.text.bodyMedium)]) &&
      valueRoom(
            context,
            value,
            _valueStyle(context),
            unit,
            context.text.labelSmall,
          ) <=
          width;

  @override
  Widget build(BuildContext context) => _width == null
      ? LayoutBuilder(builder: (context, box) => _body(context, box.maxWidth))
      : _body(context, _width);

  Widget _body(BuildContext context, double width) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    mainAxisSize: MainAxisSize.min,
    children: [
      ConstrainedBox(
        constraints: BoxConstraints(minHeight: _labelHeight),
        child: Text(label, style: context.text.bodyMedium),
      ),
      const SizedBox(height: Gap.xs),
      valueText(
        context,
        width,
        value,
        _valueStyle(context),
        unit,
        context.text.labelSmall,
      ),
    ],
  );
}

/// Stats side by side, separated by thin lines; one under the other when a word would not fit.
class StatRow extends StatelessWidget {
  const StatRow(this.children, {super.key});
  final List<Stat> children;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, box) {
      final n = children.length;
      final color = context.palette.border;
      final width = (box.maxWidth - (n - 1) * (1 + 2 * Gap.md)) / n;
      if (!children.every((s) => s.fits(context, width))) {
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            for (final (i, stat) in children.indexed) ...[
              if (i > 0)
                Container(
                  height: 1,
                  margin: const EdgeInsets.symmetric(vertical: Gap.md),
                  color: color,
                ),
              Stat._in(stat, box.maxWidth, 0),
            ],
          ],
        );
      }
      // labels of one or two lines, and the values still on one line
      final labels = children
          .map(
            (s) => textRoom(
              context,
              s.label,
              context.text.bodyMedium,
              maxWidth: width,
            ).height,
          )
          .reduce(math.max);
      return IntrinsicHeight(
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            for (final (i, stat) in children.indexed) ...[
              if (i > 0)
                Container(
                  width: 1,
                  margin: const EdgeInsets.symmetric(horizontal: Gap.md),
                  color: color,
                ),
              Expanded(child: Stat._in(stat, width, labels)),
            ],
          ],
        ),
      );
    },
  );
}

/// A stat on its own tinted tile, with a leading icon.
class StatTile extends StatelessWidget {
  const StatTile(
    this.label,
    this.icon, {
    super.key,
    this.value = '--',
    this.unit,
  }) : _width = null;

  StatTile._in(StatTile t, this._width)
    : label = t.label,
      icon = t.icon,
      value = t.value,
      unit = t.unit,
      super(key: t.key);

  final String label;
  final IconData icon;
  final String value;
  final String? unit;

  /// The room for the text, set by [StatTiles], which measures all its tiles together.
  final double? _width;

  static const _padding = Gap.md + 2;

  Stat get _stat => Stat(label, value: value, unit: unit, compact: true);

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Container(
      padding: const EdgeInsets.all(_padding),
      decoration: BoxDecoration(
        color: p.surfaceAlt,
        borderRadius: BorderRadius.circular(Radii.md),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, size: 20, color: p.primary),
          const SizedBox(height: Gap.sm),
          _width == null ? _stat : Stat._in(_stat, _width, 0),
        ],
      ),
    );
  }
}

/// Stat tiles in [columns], or one under the other when a word would not fit.
class StatTiles extends StatelessWidget {
  const StatTiles(this.tiles, {super.key, this.columns = 2});
  final List<StatTile> tiles;
  final int columns;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, box) {
      double room(int n) =>
          (box.maxWidth - (n - 1) * Gap.md) / n - 2 * StatTile._padding;
      final n = tiles.every((t) => t._stat.fits(context, room(columns)))
          ? columns
          : 1;
      return Column(
        spacing: Gap.md,
        children: [
          for (var i = 0; i < tiles.length; i += n)
            IntrinsicHeight(
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: Gap.md,
                children: [
                  for (final t in tiles.skip(i).take(n))
                    Expanded(child: StatTile._in(t, room(n))),
                ],
              ),
            ),
        ],
      );
    },
  );
}

/// Segmented pill selector (used for 1D/7D/... and Quick/Smart). Grows when a label needs more
/// lines, and puts the labels one under the other when a word would not fit.
class PillTabs extends StatelessWidget {
  const PillTabs({
    super.key,
    required this.labels,
    required this.index,
    required this.onChanged,
  });
  final List<String> labels;
  final int index;
  final ValueChanged<int> onChanged;

  static const _style = TextStyle(fontSize: 14, fontWeight: FontWeight.w600);

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    Widget tab(int i) => Semantics(
      button: true,
      selected: i == index,
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: () => onChanged(i),
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 200),
          constraints: const BoxConstraints(minHeight: 40),
          alignment: Alignment.center,
          padding: const EdgeInsets.all(Gap.xs),
          decoration: BoxDecoration(
            color: i == index ? p.primary : Colors.transparent,
            borderRadius: BorderRadius.circular(Radii.lg - Gap.xs),
          ),
          child: Text(
            labels[i],
            textAlign: TextAlign.center,
            style: _style.copyWith(color: i == index ? p.onPrimary : p.muted),
          ),
        ),
      ),
    );
    return Container(
      padding: const EdgeInsets.all(Gap.xs),
      decoration: BoxDecoration(
        color: p.surfaceAlt,
        borderRadius: BorderRadius.circular(Radii.lg),
        border: Border.all(color: p.border),
      ),
      child: LayoutBuilder(
        builder: (context, box) {
          final width = box.maxWidth / labels.length - 2 * Gap.xs;
          final tabs = [for (var i = 0; i < labels.length; i++) tab(i)];
          return wordsFit(context, width, labels.map((l) => (l, _style)))
              ? IntrinsicHeight(
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [for (final t in tabs) Expanded(child: t)],
                  ),
                )
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: tabs,
                );
        },
      ),
    );
  }
}

class IconCircle extends StatelessWidget {
  const IconCircle(this.icon, {super.key, this.color, this.size = 44});
  final IconData icon;
  final Color? color;
  final double size;

  @override
  Widget build(BuildContext context) {
    final c = color ?? context.palette.primary;
    return Container(
      width: size,
      height: size,
      alignment: Alignment.center,
      decoration: BoxDecoration(shape: BoxShape.circle, color: c.withAlpha(32)),
      child: Icon(icon, color: c, size: size * .5),
    );
  }
}

/// Status chip: an icon (or dot) plus a text label, so colour is never the only signal. A long
/// label wraps.
class StatusPill extends StatelessWidget {
  const StatusPill(
    this.label,
    this.color, {
    super.key,
    this.icon,
    this.onDark = false,
  });
  final String label;
  final Color color;
  final IconData? icon;
  final bool onDark;

  static const _style = TextStyle(fontSize: 13, fontWeight: FontWeight.w600);
  static const _iconGap = 6.0;

  double get _chrome => 2 * Gap.md + (icon == null ? 8 : 16) + _iconGap;

  /// The width of the pill with its label on one line.
  double lineWidth(BuildContext context) =>
      _chrome + textRoom(context, label, _style).line;

  /// The narrowest pill that breaks no word.
  double wordWidth(BuildContext context) =>
      _chrome + textRoom(context, label, _style).word;

  @override
  Widget build(BuildContext context) {
    final fg = onDark ? Colors.white : color;
    final mark = icon == null
        ? Container(
            width: 8,
            height: 8,
            decoration: BoxDecoration(shape: BoxShape.circle, color: color),
          )
        : Icon(icon, size: 16, color: fg);
    final text = Text(label, style: _style.copyWith(color: fg));
    return LayoutBuilder(
      builder: (context, box) {
        // too narrow for a word beside the icon: the icon goes above it
        final stacked = wordWidth(context) > box.maxWidth;
        return Container(
          padding: EdgeInsets.symmetric(
            horizontal: stacked ? Gap.sm : Gap.md,
            vertical: 6,
          ),
          decoration: BoxDecoration(
            color: onDark ? Colors.white.withAlpha(36) : color.withAlpha(30),
            borderRadius: BorderRadius.circular(Radii.lg),
          ),
          child: stacked
              ? Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [mark, text],
                )
              : Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    mark,
                    const SizedBox(width: _iconGap),
                    Flexible(child: text),
                  ],
                ),
        );
      },
    );
  }
}

/// Small "Soon" tag for features that aren't built yet.
class SoonTag extends StatelessWidget {
  const SoonTag({super.key});

  static const _style = TextStyle(fontSize: 12, fontWeight: FontWeight.w600);

  static double widthOf(BuildContext context) =>
      2 * Gap.sm + textRoom(context, context.tr('soon'), _style).line;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: Gap.sm, vertical: 3),
      decoration: BoxDecoration(
        color: p.surfaceAlt,
        borderRadius: BorderRadius.circular(Radii.sm),
      ),
      child: Text(context.tr('soon'), style: _style.copyWith(color: p.muted)),
    );
  }
}

/// A form field with its label inside, as Flutter draws it, or above the field when it would be cut
/// there. [builder] gets the label to put in its InputDecoration: null when it is above.
class LabelledField extends StatelessWidget {
  const LabelledField(
    this.label, {
    super.key,
    this.prefix = true,
    this.suffix = false,
    this.hint,
    required this.builder,
  });
  final String label;

  /// An example shown in the empty field: when it does not fit on one line, the label is above too.
  final String? hint;

  /// Whether the field has an icon at the start, and a button at the end.
  final bool prefix, suffix;
  final Widget Function(String? label) builder;

  // what Material 3 puts beside the label: an icon and its gap, or the padding of the field
  static const _icon = kMinInteractiveDimension + 4, _padding = 16.0;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, box) {
      final room =
          box.maxWidth -
          (prefix ? _icon : _padding) -
          (suffix ? _icon : _padding);
      final inside = [
        label,
        ?hint,
      ].every((t) => textRoom(context, t, context.text.bodyLarge).line <= room);
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (!inside)
            ExcludeSemantics(
              child: Padding(
                padding: const EdgeInsets.only(bottom: Gap.xs),
                child: Text(label, style: context.text.labelMedium),
              ),
            ),
          Semantics(
            label: inside ? null : label,
            child: builder(inside ? label : null),
          ),
        ],
      );
    },
  );
}

/// A drop-down list of (value, text). It grows when a text needs more than one line, and drops its
/// icon when a word would not fit beside it.
class LabelledDropdown extends StatelessWidget {
  const LabelledDropdown(
    this.label, {
    super.key,
    required this.icon,
    required this.value,
    required this.items,
    required this.onChanged,
  });
  final String label;
  final IconData icon;
  final String? value;
  final List<(String, String)> items;
  final ValueChanged<String?> onChanged;

  @override
  Widget build(BuildContext context) => LabelledField(
    label,
    suffix: true,
    builder: (label) => LayoutBuilder(
      builder: (context, box) {
        const arrow = 24.0;
        final style = context.text.titleMedium!;
        final full = box.maxWidth - 2 * LabelledField._padding - arrow;
        final besideIcon =
            box.maxWidth - LabelledField._icon - LabelledField._padding - arrow;
        final withIcon = wordsFit(context, besideIcon, [
          for (final i in items) (i.$2, style),
        ]);
        final room = withIcon ? besideIcon : full;
        // the height Flutter gives a dense drop-down
        final height = math.max(
          arrow,
          MediaQuery.textScalerOf(
            context,
          ).scale(style.fontSize! * (style.height ?? 1)),
        );
        final oneLine = items
            .map((i) => textRoom(context, i.$2, style))
            .every((t) => t.line <= room && t.height <= height + .5);
        return DropdownButtonFormField<String>(
          initialValue: value,
          isExpanded: true,
          isDense: oneLine,
          itemHeight: oneLine ? kMinInteractiveDimension : null,
          decoration: InputDecoration(
            labelText: label,
            prefixIcon: withIcon ? Icon(icon) : null,
          ),
          items: [
            for (final (value, text) in items)
              DropdownMenuItem(value: value, child: Text(text)),
          ],
          onChanged: onChanged,
        );
      },
    ),
  );
}

/// Whether a chip of at most [maxWidth] has room for its icon beside [label] on one line. Without
/// its icon the chip has room for a longer word.
bool chipIconFits(
  BuildContext context,
  String label,
  TextStyle style,
  double maxWidth,
) {
  // the icon is as high as the label; the rest is the padding of the chip
  final text = textRoom(context, label, style);
  return text.line + text.height + 2 * Gap.lg + 2 <= maxWidth;
}

/// Big pill-shaped main action. Pass null to disable. Grows when the label needs more lines.
class PrimaryButton extends StatelessWidget {
  const PrimaryButton(
    this.label, {
    super.key,
    required this.onPressed,
    this.icon,
  });
  final String label;
  final VoidCallback? onPressed;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final enabled = onPressed != null;
    final shape = RoundedRectangleBorder(
      borderRadius: BorderRadius.circular(28),
    );
    return ConstrainedBox(
      constraints: const BoxConstraints(
        minWidth: double.infinity,
        minHeight: 56,
      ),
      child: DecoratedBox(
        decoration: ShapeDecoration(
          shape: shape,
          gradient: enabled ? p.cta : null,
          color: enabled ? null : p.border,
          shadows: enabled
              ? [
                  BoxShadow(
                    color: p.ctaEnd.withAlpha(70),
                    blurRadius: 18,
                    offset: const Offset(0, 6),
                  ),
                ]
              : null,
        ),
        child: FilledButton(
          onPressed: onPressed,
          style: FilledButton.styleFrom(
            backgroundColor: Colors.transparent,
            disabledBackgroundColor: Colors.transparent,
            shadowColor: Colors.transparent,
            foregroundColor: p.onPrimary,
            disabledForegroundColor: p.muted,
            shape: shape,
            textStyle: const TextStyle(
              fontFamily: kSystemFont,
              fontSize: 17,
              fontWeight: FontWeight.w700,
            ),
          ),
          child: ButtonLabel(label, icon),
        ),
      ),
    );
  }
}

/// Quieter secondary action. Grows when the label needs more lines.
class SoftButton extends StatelessWidget {
  const SoftButton(this.label, {super.key, required this.onPressed, this.icon});
  final String label;
  final VoidCallback? onPressed;
  final IconData? icon;

  static const _style = TextStyle(
    fontFamily: kSystemFont,
    fontSize: 16,
    fontWeight: FontWeight.w600,
  );

  /// Whether [label] and an icon fit in a button of [width] without breaking a word.
  static bool fits(BuildContext context, double width, String label) =>
      wordsFit(context, width - 2 * 24 - ButtonLabel.iconRoom, [
        (label, _style),
      ]);

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return ConstrainedBox(
      constraints: const BoxConstraints(
        minWidth: double.infinity,
        minHeight: 52,
      ),
      child: FilledButton(
        onPressed: onPressed,
        style: FilledButton.styleFrom(
          backgroundColor: p.primarySoft,
          foregroundColor: p.primary,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(26),
          ),
          textStyle: _style,
        ),
        child: ButtonLabel(label, icon),
      ),
    );
  }
}

/// The label of a full-width button, wrapped and centred, with its icon beside it.
class ButtonLabel extends StatelessWidget {
  const ButtonLabel(this.label, this.icon, {super.key});
  final String label;
  final IconData? icon;

  static const _iconSize = 20.0;

  /// The icon and the space after it.
  static const iconRoom = _iconSize + Gap.sm;

  @override
  Widget build(BuildContext context) => Padding(
    // only shows when the label takes more than one line
    padding: const EdgeInsets.symmetric(vertical: Gap.sm),
    child: Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        if (icon != null) ...[
          Icon(icon, size: _iconSize),
          const SizedBox(width: Gap.sm),
        ],
        Flexible(child: Text(label, textAlign: TextAlign.center)),
      ],
    ),
  );
}

/// Centered icon, title and message for screens or sections with nothing to show yet.
class EmptyState extends StatelessWidget {
  const EmptyState({
    super.key,
    required this.icon,
    required this.title,
    required this.message,
    this.soon = false,
  });
  final IconData icon;
  final String title, message;
  final bool soon;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: Gap.xl, horizontal: Gap.lg),
    child: Column(
      children: [
        IconCircle(icon, size: 72),
        const SizedBox(height: Gap.lg),
        Text(
          title,
          style: context.text.titleLarge,
          textAlign: TextAlign.center,
        ),
        const SizedBox(height: Gap.sm),
        GluedText(
          message,
          style: context.text.bodyMedium,
          textAlign: TextAlign.center,
        ),
        if (soon) ...[const SizedBox(height: Gap.md), const SoonTag()],
      ],
    ),
  );
}

/// The DMS logo: a drop inside a gradient badge.
class BrandMark extends StatelessWidget {
  const BrandMark({super.key, this.size = 44});
  final double size;

  @override
  Widget build(BuildContext context) => Container(
    width: size,
    height: size,
    decoration: BoxDecoration(
      gradient: context.palette.cta,
      borderRadius: BorderRadius.circular(size * .32),
      boxShadow: [
        BoxShadow(
          color: context.palette.shadow,
          blurRadius: 12,
          offset: const Offset(0, 4),
        ),
      ],
    ),
    child: Icon(
      Icons.water_drop_rounded,
      color: context.palette.onPrimary,
      size: size * .55,
    ),
  );
}

/// Titled card holding a list of [SettingsTile]s separated by hairlines.
class SettingsGroup extends StatelessWidget {
  const SettingsGroup(this.title, this.children, {super.key});
  final String title;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Padding(
        padding: const EdgeInsetsDirectional.only(
          start: Gap.xs,
          bottom: Gap.sm,
        ),
        child: Semantics(
          header: true,
          child: Text(
            title,
            style: context.text.labelMedium!.copyWith(
              color: context.palette.muted,
            ),
          ),
        ),
      ),
      AppCard(
        padding: EdgeInsets.zero,
        child: Column(
          children: [
            for (var i = 0; i < children.length; i++) ...[
              if (i > 0) const Divider(indent: 68),
              children[i],
            ],
          ],
        ),
      ),
    ],
  );
}

/// Settings row: leading icon, title, optional value, trailing arrow (or "Soon" tag). The value goes
/// under the title when it would be cut or a word would be broken, and the icon above it when even
/// the full row is too narrow for a word.
class SettingsTile extends StatelessWidget {
  const SettingsTile(
    this.icon,
    this.title, {
    super.key,
    this.value,
    this.onTap,
    this.soon = false,
  });
  final IconData icon;
  final String title;
  final String? value;
  final VoidCallback? onTap;
  final bool soon;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final titleStyle = context.text.bodyLarge!.copyWith(
      fontWeight: FontWeight.w500,
    );
    final valueStyle = context.text.bodyMedium;
    final arrow = onTap != null && !soon;
    return InkWell(
      onTap: onTap,
      child: ConstrainedBox(
        constraints: const BoxConstraints(minHeight: 60),
        child: Padding(
          padding: const EdgeInsets.symmetric(
            horizontal: Gap.lg,
            vertical: Gap.md,
          ),
          child: LayoutBuilder(
            builder: (context, box) {
              const icon = 38.0, iconGap = Gap.md + 2, arrowRoom = Gap.xs + 24;
              final end =
                  (soon ? Gap.sm + SoonTag.widthOf(context) : 0) +
                  (arrow ? arrowRoom : 0);
              final row = box.maxWidth - end;
              final words = [
                (title, titleStyle),
                if (value != null) (value!, valueStyle),
              ];
              // beside each other, the title and the value get one half each
              final half = (row - icon - iconGap) / 2;
              final beside =
                  value == null ||
                  (wordsFit(context, half, words.take(1)) &&
                      textRoom(context, value!, valueStyle).line <=
                          half - Gap.sm);
              final iconAbove =
                  (value == null || !beside) &&
                  !wordsFit(context, row - icon - iconGap, words);
              final leading = IconCircle(this.icon, size: icon);
              return Row(
                children: [
                  if (!iconAbove) ...[leading, const SizedBox(width: iconGap)],
                  Expanded(
                    child: !iconAbove && beside
                        ? Text(title, style: titleStyle)
                        : Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              if (iconAbove) ...[
                                leading,
                                const SizedBox(height: Gap.sm),
                              ],
                              Text(title, style: titleStyle),
                              if (value != null)
                                GluedText(value!, style: valueStyle),
                            ],
                          ),
                  ),
                  if (value != null && beside)
                    Flexible(
                      child: Padding(
                        padding: const EdgeInsetsDirectional.only(
                          start: Gap.sm,
                        ),
                        child: GluedText(
                          value!,
                          textAlign: TextAlign.end,
                          style: valueStyle,
                        ),
                      ),
                    ),
                  if (soon) ...[const SizedBox(width: Gap.sm), const SoonTag()],
                  if (arrow) ...[
                    const SizedBox(width: Gap.xs),
                    Icon(Icons.chevron_right_rounded, color: p.hint),
                  ],
                ],
              );
            },
          ),
        ),
      ),
    );
  }
}

/// Short message at the bottom of the screen.
void showSnack(BuildContext context, String message) =>
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));

/// What to tell the user about a failed action.
String errorText(BuildContext context, Object error) {
  if (error is AppException) return context.tr(error.key);
  return context.tr('error_generic');
}

/// "Mar 4 · 9:30 AM" in the current locale.
String dateTimeLabel(BuildContext context, DateTime t) {
  final loc = MaterialLocalizations.of(context);
  return '${loc.formatShortMonthDay(t)} · ${loc.formatTimeOfDay(TimeOfDay.fromDateTime(t))}';
}

String timeLabel(BuildContext context, DateTime t) => MaterialLocalizations.of(
  context,
).formatTimeOfDay(TimeOfDay.fromDateTime(t));

/// Spinner for a screen or section that is still loading.
class LoadingState extends StatelessWidget {
  const LoadingState({super.key});

  @override
  Widget build(BuildContext context) => const Padding(
    padding: EdgeInsets.symmetric(vertical: Gap.xxl * 2),
    child: Center(child: CircularProgressIndicator()),
  );
}

/// Like [EmptyState], for a load that failed, with a retry button.
class ErrorState extends StatelessWidget {
  const ErrorState({super.key, required this.message, required this.onRetry});
  final String message;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: Gap.xl, horizontal: Gap.lg),
    child: Column(
      children: [
        IconCircle(
          Icons.cloud_off_rounded,
          size: 72,
          color: context.palette.critical,
        ),
        const SizedBox(height: Gap.lg),
        Text(
          context.tr('load_failed'),
          style: context.text.titleLarge,
          textAlign: TextAlign.center,
        ),
        const SizedBox(height: Gap.sm),
        Text(
          message,
          style: context.text.bodyMedium,
          textAlign: TextAlign.center,
        ),
        const SizedBox(height: Gap.lg),
        SoftButton(
          context.tr('retry'),
          icon: Icons.refresh_rounded,
          onPressed: onRetry,
        ),
      ],
    ),
  );
}

/// Inline error line under a form.
class ErrorBanner extends StatelessWidget {
  const ErrorBanner(this.message, {super.key});
  final String message;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Semantics(
      liveRegion: true,
      child: Container(
        padding: const EdgeInsets.all(Gap.md),
        decoration: BoxDecoration(
          color: p.critical.withAlpha(20),
          borderRadius: BorderRadius.circular(Radii.md),
          border: Border.all(color: p.critical.withAlpha(90)),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(Icons.error_outline_rounded, size: 20, color: p.critical),
            const SizedBox(width: Gap.sm),
            Expanded(
              child: GluedText(
                message,
                style: context.text.bodyMedium!.copyWith(color: p.ink),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// App bar of a pushed page. A title too long for one line wraps, and the bar grows with it.
AppBar pageBar(BuildContext context, String title, {List<Widget>? actions}) {
  const oneLine = kToolbarHeight, side = NavigationToolbar.kMiddleSpacing;
  // what is left between the back arrow (or nothing) and the action icons
  final back = ModalRoute.of(context)?.impliesAppBarDismissal ?? false;
  final room =
      MediaQuery.sizeOf(context).width -
      MediaQuery.paddingOf(context).horizontal -
      (back ? kToolbarHeight : 0) -
      kMinInteractiveDimension * (actions?.length ?? 0) -
      2 * side;
  final height = textRoom(
    context,
    title,
    Theme.of(context).appBarTheme.titleTextStyle,
    maxWidth: room,
    // the limit AppBar itself puts on its title
    scaler: MediaQuery.textScalerOf(context).clamp(maxScaleFactor: 1.34),
  ).height;
  return AppBar(
    toolbarHeight: math.max(oneLine, height + Gap.lg),
    title: Text(title, softWrap: true, overflow: TextOverflow.clip),
    actions: actions,
  );
}

/// Standard pushed page: app bar plus a padded scrolling body.
class SubPage extends StatelessWidget {
  const SubPage({
    super.key,
    required this.title,
    required this.children,
    this.actions,
    this.onRefresh,
    this.controller,
  });
  final String title;
  final List<Widget> children;
  final List<Widget>? actions;
  final Future<void> Function()? onRefresh;
  final ScrollController? controller;

  @override
  Widget build(BuildContext context) {
    Widget list = ListView(
      controller: controller,
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.fromLTRB(Gap.page, Gap.sm, Gap.page, Gap.xl),
      children: children,
    );
    if (onRefresh != null) {
      list = RefreshIndicator(onRefresh: onRefresh!, child: list);
    }
    return Scaffold(
      appBar: pageBar(context, title, actions: actions),
      body: SafeArea(child: list),
    );
  }
}
