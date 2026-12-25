import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'app_state.dart';
import 'common.dart';
import 'l10n.dart';
import 'repositories.dart';
import 'scale_scanner.dart';
import 'theme.dart';
import 'weight.dart';
import 'weight_history_screen.dart';

/// Weighing with the Mi Smart Scale 2: find the scale, follow the weight until it is
/// steady, and save it only when the patient confirms it.
///
/// Every situation has one status (title, one short line, icon and colour) and a clear
/// next action. Two layouts: an information layout (ready, cancelled, not found and
/// the Bluetooth problems) and the weighing layout (the weight inside a ring). No
/// number is shown before the scale has really sent one.
class ScaleScreen extends StatefulWidget {
  const ScaleScreen({super.key, this.scanner, this.session});

  /// The Bluetooth scanner; tests pass a fake. Default: flutter_blue_plus.
  final ScaleScanner? scanner;

  /// Tests may pass a session with short timeouts.
  final ScaleSession? session;

  @override
  State<ScaleScreen> createState() => _ScaleScreenState();
}

/// The look of one status: title, explanation, icon, and whether it is a problem.
typedef _StatusLook = ({String title, String body, IconData icon, _Tone tone});

enum _Tone { neutral, busy, good, problem }

class _ScaleScreenState extends State<ScaleScreen> {
  late final ScaleScanner _scanner = widget.scanner ?? BluePlusScaleScanner();
  late final ScaleSession _session = widget.session ?? ScaleSession(_scanner);
  final _height = TextEditingController();
  bool _heightSet = false;

  @override
  void dispose() {
    _session.dispose();
    _height.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final h = heightFromText(_height.text);
    if (h != null && !validHeightCm(h)) {
      showSnack(context, context.tr('v_height'));
      return;
    }
    final weights = AppScope.read<WeightData>(context);
    final saved = await _session.confirm(context.repos.weights, heightCm: h);
    if (saved != null && mounted) {
      weights.add(saved);
      showSnack(context, context.tr('weight_saved'));
    }
  }

  /// "Cancel scanning": stop the scan and go back. Nothing is saved; the previous
  /// screen says so. Leaving never waits for Bluetooth.
  void _cancel() {
    _session.stop();
    showSnack(context, context.tr('scale_cancelled_snack'));
    Navigator.maybePop(context);
  }

  Future<void> _turnOnBluetooth() async {
    final on = await _scanner.requestBluetoothOn();
    if (on && mounted) await _session.start();
  }

  bool _weighing(ScaleStatus s) => switch (s) {
    ScaleStatus.searching ||
    ScaleStatus.detected ||
    ScaleStatus.receiving ||
    ScaleStatus.holdStill ||
    ScaleStatus.stabilized ||
    ScaleStatus.saving ||
    ScaleStatus.saved ||
    ScaleStatus.alreadySaved => true,
    _ => false,
  };

  _StatusLook _look(ScaleStatus s) => switch (s) {
    ScaleStatus.ready => (
      title: 'scale_ready',
      body: 'scale_ready_body',
      icon: Icons.monitor_weight_outlined,
      tone: _Tone.neutral,
    ),
    ScaleStatus.searching => (
      title: 'scale_searching',
      body: 'scale_searching_body',
      icon: Icons.bluetooth_searching_rounded,
      tone: _Tone.busy,
    ),
    ScaleStatus.detected => (
      title: 'scale_detected',
      body: 'scale_detected_body',
      icon: Icons.bluetooth_connected_rounded,
      tone: _Tone.busy,
    ),
    ScaleStatus.receiving => (
      title: 'scale_receiving',
      body: 'scale_receiving_body',
      icon: Icons.sync_rounded,
      tone: _Tone.busy,
    ),
    ScaleStatus.holdStill => (
      title: 'scale_hold',
      body: 'scale_hold_body',
      icon: Icons.accessibility_new_rounded,
      tone: _Tone.busy,
    ),
    ScaleStatus.stabilized => (
      title: 'scale_stabilized',
      body: 'scale_stabilized_body',
      icon: Icons.check_circle_outline_rounded,
      tone: _Tone.good,
    ),
    ScaleStatus.saving => (
      title: 'scale_stabilized',
      body: 'scale_saving_body',
      icon: Icons.cloud_upload_outlined,
      tone: _Tone.good,
    ),
    ScaleStatus.saved => (
      title: 'scale_saved',
      body: 'scale_saved_body',
      icon: Icons.check_circle_rounded,
      tone: _Tone.good,
    ),
    ScaleStatus.alreadySaved => (
      title: 'scale_already_title',
      body: 'scale_already_saved',
      icon: Icons.check_circle_outline_rounded,
      tone: _Tone.neutral,
    ),
    ScaleStatus.notFound => (
      title: 'scale_not_found',
      body: 'scale_not_found_body',
      icon: Icons.search_off_rounded,
      tone: _Tone.problem,
    ),
    ScaleStatus.cancelled => (
      title: 'scale_cancelled',
      body: 'scale_cancelled_body',
      icon: Icons.cancel_outlined,
      tone: _Tone.neutral,
    ),
    ScaleStatus.bluetoothOff => (
      title: 'scale_bt_off',
      body: 'scale_bt_off_body',
      icon: Icons.bluetooth_disabled_rounded,
      tone: _Tone.problem,
    ),
    ScaleStatus.permissionRequired => (
      title: 'scale_denied',
      body: 'scale_denied_body',
      icon: Icons.lock_outline_rounded,
      tone: _Tone.problem,
    ),
    ScaleStatus.locationOff => (
      title: 'scale_location_off',
      body: 'scale_location_off_body',
      icon: Icons.location_off_outlined,
      tone: _Tone.problem,
    ),
    ScaleStatus.unsupported => (
      title: 'scale_unsupported',
      body: 'scale_unsupported_body',
      icon: Icons.bluetooth_disabled_rounded,
      tone: _Tone.problem,
    ),
    ScaleStatus.failed => (
      title: 'scale_failed',
      body: 'scale_failed_body',
      icon: Icons.error_outline_rounded,
      tone: _Tone.problem,
    ),
  };

  Color _toneColor(_Tone t) {
    final p = context.palette;
    return switch (t) {
      _Tone.neutral || _Tone.busy => p.primary,
      _Tone.good => p.normal,
      _Tone.problem => p.critical,
    };
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: _session,
    builder: (context, _) {
      final s = _session;
      // the height of the last reading, once, as the default for this one
      if (!_heightSet && s.phase == ScalePhase.steady) {
        _heightSet = true;
        final last = context.weights.lastHeightCm;
        if (last != null) _height.text = cmText(last);
      }
      final status = s.status;
      return SubPage(
        title: kScaleName,
        children: _weighing(status)
            ? _weighView(s, status)
            : _infoView(s, status),
      );
    },
  );

  // ---------- information layout: ready, cancelled, not found, problems ----------

  List<Widget> _infoView(ScaleSession s, ScaleStatus status) {
    final p = context.palette;
    final look = _look(status);
    final color = _toneColor(look.tone);
    final ready = status == ScaleStatus.ready;
    return [
      const SizedBox(height: Gap.md),
      _StatusHeader(
        icon: look.icon,
        color: color,
        title: context.tr(look.title),
        body: context.tr(look.body),
      ),
      const SizedBox(height: Gap.xl),
      // next actions: one primary, then a clearly different secondary
      ...switch (status) {
        ScaleStatus.ready => [
          PrimaryButton(
            context.tr('scale_start'),
            icon: Icons.bluetooth_searching_rounded,
            onPressed: s.start,
          ),
        ],
        ScaleStatus.bluetoothOff => [
          PrimaryButton(
            context.tr('scale_turn_on_bt'),
            icon: Icons.bluetooth_rounded,
            onPressed: _turnOnBluetooth,
          ),
          const SizedBox(height: Gap.sm),
          _SecondaryButton(
            context.tr('retry'),
            icon: Icons.refresh_rounded,
            onPressed: s.start,
          ),
        ],
        ScaleStatus.cancelled => [
          PrimaryButton(
            context.tr('scale_start_again'),
            icon: Icons.bluetooth_searching_rounded,
            onPressed: s.start,
          ),
        ],
        _ => [
          PrimaryButton(
            context.tr('retry'),
            icon: Icons.refresh_rounded,
            onPressed: s.start,
          ),
        ],
      },
      const SizedBox(height: Gap.sm),
      _SecondaryButton(
        context.tr('scale_enter_manual'),
        icon: Icons.edit_outlined,
        onPressed: () => showManualWeightSheet(context),
      ),
      const SizedBox(height: Gap.xl),
      // how it works, in a card: one sentence and three one-line tips
      AppCard(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(Icons.bluetooth_rounded, size: 20, color: p.primary),
                const SizedBox(width: Gap.md),
                Expanded(
                  child: Text(
                    context.tr('scale_info'),
                    style: context.text.bodyMedium!.copyWith(color: p.ink),
                  ),
                ),
              ],
            ),
            const Divider(height: Gap.xl),
            Text(
              context.tr(ready ? 'scale_how' : 'scale_tips_title'),
              style: context.text.labelMedium,
            ),
            const SizedBox(height: Gap.sm),
            for (final (icon, key) in const [
              (Icons.straighten_rounded, 'scale_tip_floor'),
              (Icons.scale_outlined, 'scale_tip_unit'),
              (Icons.phone_android_rounded, 'scale_tip_near'),
            ])
              Padding(
                padding: const EdgeInsets.symmetric(vertical: Gap.xs),
                child: Row(
                  children: [
                    Icon(icon, size: 20, color: p.primary),
                    const SizedBox(width: Gap.md),
                    Expanded(
                      child: Text(
                        context.tr(key),
                        style: context.text.bodyMedium!.copyWith(color: p.ink),
                      ),
                    ),
                  ],
                ),
              ),
          ],
        ),
      ),
      const SizedBox(height: Gap.md),
      Text(
        context.tr('scale_only_weight'),
        textAlign: TextAlign.center,
        style: context.text.labelSmall,
      ),
    ];
  }

  // ---------- weighing layout ----------

  List<Widget> _weighView(ScaleSession s, ScaleStatus status) {
    final look = _look(status);
    final steady =
        status == ScaleStatus.stabilized ||
        status == ScaleStatus.saving ||
        status == ScaleStatus.saved;
    final kg = status == ScaleStatus.saved ? s.saved?.kg : s.kg;
    return [
      const SizedBox(height: Gap.md),
      _StatusHeader(
        icon: look.icon,
        color: _toneColor(look.tone),
        title: context.tr(look.title),
        body: context.tr(look.body),
        compact: true,
      ),
      const SizedBox(height: Gap.xl),
      Center(
        child: _WeightDial(
          kg: kg,
          steady: steady,
          busy: s.scanning,
          done: status == ScaleStatus.saved,
        ),
      ),
      const SizedBox(height: Gap.xl),
      ..._weighActions(s, status),
    ];
  }

  List<Widget> _weighActions(ScaleSession s, ScaleStatus status) {
    final p = context.palette;
    switch (status) {
      case ScaleStatus.stabilized || ScaleStatus.saving:
        final busy = status == ScaleStatus.saving;
        final bmi = bmiOf(s.kg, heightFromText(_height.text));
        return [
          LabelledField(
            context.tr('height_cm_optional'),
            builder: (label) => TextField(
              key: const ValueKey('scale-height'),
              controller: _height,
              enabled: !busy,
              keyboardType: const TextInputType.numberWithOptions(
                decimal: true,
              ),
              inputFormatters: [DecimalInputFormatter()],
              onChanged: (_) => setState(() {}),
              // when the keyboard opens, scroll far enough to also show Save below
              scrollPadding: const EdgeInsets.only(bottom: 200),
              decoration: InputDecoration(
                labelText: label,
                suffixText: 'cm',
                prefixIcon: const Icon(Icons.height_rounded),
              ),
            ),
          ),
          const SizedBox(height: Gap.sm),
          Text(
            bmi == null
                ? context.tr('bmi_needs_height')
                : context.tr('bmi_preview', {'bmi': bmi.toStringAsFixed(1)}),
            textAlign: TextAlign.center,
            style: context.text.bodyMedium!.copyWith(
              color: p.ink,
              fontWeight: FontWeight.w600,
            ),
          ),
          const SizedBox(height: Gap.md),
          // a failed save keeps the reading and the height: one compact line, and
          // Save becomes "Try again"
          if (s.saveError != null)
            WeightSaveError(weightSaveErrorText(context, s.saveError!)),
          if (busy)
            const Padding(
              padding: EdgeInsets.only(bottom: Gap.sm),
              child: LinearProgressIndicator(),
            ),
          PrimaryButton(
            context.tr(
              busy
                  ? 'saving'
                  : s.saveError != null
                  ? 'retry'
                  : 'save',
            ),
            icon: busy ? null : Icons.check_rounded,
            onPressed: busy ? null : _save,
          ),
          const SizedBox(height: Gap.sm),
          _SecondaryButton(
            context.tr('scale_discard'),
            icon: Icons.refresh_rounded,
            onPressed: busy ? null : s.discard,
          ),
        ];
      case ScaleStatus.saved:
        return [
          PrimaryButton(
            context.tr('done'),
            onPressed: () => Navigator.maybePop(context),
          ),
          const SizedBox(height: Gap.sm),
          _SecondaryButton(
            context.tr('scale_again'),
            icon: Icons.refresh_rounded,
            onPressed: s.start,
          ),
        ];
      default: // searching, detected, receiving, keep still, already saved
        return [
          _SecondaryButton(
            context.tr('scale_cancel'),
            icon: Icons.close_rounded,
            onPressed: _cancel,
          ),
        ];
    }
  }
}

/// The status of the screen: an icon in a tinted circle, a title and one short line.
class _StatusHeader extends StatelessWidget {
  const _StatusHeader({
    required this.icon,
    required this.color,
    required this.title,
    required this.body,
    this.compact = false,
  });
  final IconData icon;
  final Color color;
  final String title, body;
  final bool compact;

  @override
  Widget build(BuildContext context) => Semantics(
    liveRegion: true,
    child: Column(
      children: [
        if (!compact) ...[
          IconCircle(icon, size: 64, color: color),
          const SizedBox(height: Gap.md),
        ],
        Row(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            if (compact) ...[
              Icon(icon, size: 22, color: color),
              const SizedBox(width: Gap.sm),
            ],
            Flexible(
              child: Text(
                title,
                key: const ValueKey('scale-title'),
                textAlign: TextAlign.center,
                style: context.text.titleLarge,
              ),
            ),
          ],
        ),
        const SizedBox(height: Gap.xs),
        Text(
          body,
          key: const ValueKey('scale-status'),
          textAlign: TextAlign.center,
          style: context.text.bodyMedium!.copyWith(color: context.palette.ink),
        ),
      ],
    ),
  );
}

/// A full-width secondary action: outlined, clearly different from the filled
/// primary button, and as easy to tap (at least 52 px high).
class _SecondaryButton extends StatelessWidget {
  const _SecondaryButton(this.label, {required this.onPressed, this.icon});
  final String label;
  final VoidCallback? onPressed;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return ConstrainedBox(
      constraints: const BoxConstraints(
        minWidth: double.infinity,
        minHeight: 52,
      ),
      child: OutlinedButton.icon(
        onPressed: onPressed,
        icon: icon == null ? const SizedBox.shrink() : Icon(icon, size: 20),
        label: ButtonLabel(label, null),
        style: OutlinedButton.styleFrom(
          foregroundColor: p.primary,
          side: BorderSide(
            color: onPressed == null ? p.border : p.primary,
            width: 1.5,
          ),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(26),
          ),
          textStyle: const TextStyle(
            fontFamily: kSystemFont,
            fontSize: 16,
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
    );
  }
}

/// The weight inside a ring: a spinning ring while looking or measuring, a full ring
/// (and a check) once the weight is steady. "--" until the scale sent a weight.
class _WeightDial extends StatelessWidget {
  const _WeightDial({
    required this.kg,
    required this.steady,
    required this.busy,
    required this.done,
  });
  final double? kg;
  final bool steady, busy, done;

  static const _ring = 8.0, _iconSize = 28.0;

  @override
  Widget build(BuildContext context) =>
      LayoutBuilder(builder: (context, box) => _dial(context, box.maxWidth));

  Widget _dial(BuildContext context, double maxWidth) {
    final p = context.palette;
    final base = (MediaQuery.sizeOf(context).width * .6).clamp(180.0, 240.0);
    final value = kg;
    final valueColor = steady
        ? p.primary
        : (value ?? 0) > 0
        ? p.ink
        : p.muted;
    TextStyle number(double fontSize) => TextStyle(
      fontSize: fontSize,
      fontWeight: FontWeight.w700,
      height: 1.1,
      letterSpacing: -1,
      color: valueColor,
    );
    final unit = context.text.titleMedium!.copyWith(color: p.muted);
    // the widest weight, so the dial keeps its size while the weight changes
    const widest = '000.00';
    // the circle needed for a number with the check mark above it and the unit under it
    double needed(double fontSize) {
      final n = textRoom(context, widest, number(fontSize));
      final u = textRoom(context, 'kg', unit);
      final top = steady ? _iconSize : 0.0,
          half = (top + n.height + u.height) / 2;
      // the middle of the number is not the middle of the circle
      final y = (top + n.height / 2 - half).abs() + n.height * .35;
      final corner = math.sqrt(math.pow(n.line / 2, 2) + y * y);
      return 2 * (math.max(corner, half) + _ring + Gap.sm);
    }

    var fontSize = base * .24, size = base;
    double? numberWidth;
    if (valueLine(context, widest, number(fontSize), 'kg', unit) >
        base - 2 * _ring) {
      // the dial grows with the text, up to the width of the page; then the number stops growing
      while (needed(fontSize) > maxWidth && fontSize > 12) {
        fontSize -= 1;
      }
      size = needed(fontSize).clamp(math.min(base, maxWidth), maxWidth);
      // the unit wraps under the number
      numberWidth = textRoom(context, widest, number(fontSize)).line + 1;
    }
    return SizedBox.square(
      dimension: size,
      child: Stack(
        alignment: Alignment.center,
        children: [
          // the track
          Container(
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: p.surface,
              border: Border.all(
                color: steady ? p.primary : p.primarySoft,
                width: _ring,
              ),
            ),
          ),
          if (busy)
            Positioned.fill(
              child: CircularProgressIndicator(
                strokeWidth: _ring,
                color: p.primaryBright,
                backgroundColor: Colors.transparent,
                semanticsLabel: context.tr('scale_searching'),
              ),
            ),
          Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (steady)
                Icon(
                  done ? Icons.check_circle_rounded : Icons.check_rounded,
                  color: p.primary,
                  size: _iconSize,
                ),
              // digits always left to right, also in Arabic
              ConstrainedBox(
                constraints: BoxConstraints(
                  maxWidth: numberWidth ?? double.infinity,
                ),
                child: Text.rich(
                  TextSpan(
                    children: [
                      TextSpan(
                        text: value == null ? '--' : kgText(value),
                        style: number(fontSize),
                      ),
                      TextSpan(text: ' kg', style: unit),
                    ],
                  ),
                  key: const ValueKey('scale-kg'),
                  textAlign: numberWidth == null ? null : TextAlign.center,
                  textDirection: TextDirection.ltr,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}
