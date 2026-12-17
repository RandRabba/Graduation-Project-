import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'app_error.dart';
import 'app_state.dart';
import 'common.dart';
import 'l10n.dart';
import 'repositories.dart';
import 'scale_screen.dart';
import 'theme.dart';
import 'weight.dart';

/// Every stored weight of the patient (scale and manual), newest first, page by page.
class WeightHistoryScreen extends StatefulWidget {
  const WeightHistoryScreen({super.key});

  @override
  State<WeightHistoryScreen> createState() => _WeightHistoryScreenState();
}

class _WeightHistoryScreenState extends State<WeightHistoryScreen> {
  static const _page = 50;

  /// Keyed by id so a refresh or overlapping page never shows a reading twice.
  final _byId = <String, WeightReading>{};
  final _scroll = ScrollController();
  DateTime? _next;
  bool _loading = true, _more = false;
  Object? _error;

  List<WeightReading> get _sorted =>
      _byId.values.toList()..sort((a, b) => b.at.compareTo(a.at));

  @override
  void initState() {
    super.initState();
    _scroll.addListener(() {
      if (_scroll.position.extentAfter < 400) _loadMore();
    });
    _load();
  }

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  Future<Paged<WeightReading>> _fetch(DateTime? before) =>
      context.repos.weights.history(limit: _page, before: before);

  Future<void> _load() async {
    setState(() {
      _loading = _byId.isEmpty;
      _error = null;
    });
    try {
      final page = await _fetch(null);
      if (!mounted) return;
      setState(() {
        _byId
          ..clear()
          ..addAll({for (final r in page.items) r.id: r});
        _next = page.nextBefore;
      });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _loadMore() async {
    if (_more || _loading || _next == null) return;
    setState(() => _more = true);
    try {
      final page = await _fetch(_next);
      if (!mounted) return;
      setState(() {
        for (final r in page.items) {
          _byId[r.id] = r;
        }
        _next = page.nextBefore;
      });
    } catch (e) {
      if (mounted) showSnack(context, errorText(context, e));
    } finally {
      if (mounted) setState(() => _more = false);
    }
  }

  Future<void> _addManual() async {
    final saved = await showManualWeightSheet(context);
    if (saved == null || !mounted) return;
    setState(() => _byId[saved.id] = saved);
  }

  Future<void> _weighIn() async {
    await Navigator.of(
      context,
    ).push(MaterialPageRoute(builder: (_) => const ScaleScreen()));
    if (mounted) await _load();
  }

  @override
  Widget build(BuildContext context) {
    final readings = _sorted;
    return SubPage(
      title: context.tr('weight_history'),
      controller: _scroll,
      onRefresh: _load,
      actions: [
        IconButton(
          tooltip: context.tr('weigh_in'),
          onPressed: _weighIn,
          icon: const Icon(Icons.monitor_weight_outlined),
        ),
        IconButton(
          tooltip: context.tr('enter_weight'),
          onPressed: _addManual,
          icon: const Icon(Icons.add_rounded),
        ),
      ],
      children: [
        if (_loading)
          const LoadingState()
        else if (_error != null && readings.isEmpty)
          ErrorState(message: errorText(context, _error!), onRetry: _load)
        else if (readings.isEmpty) ...[
          EmptyState(
            icon: Icons.monitor_weight_outlined,
            title: context.tr('no_weights'),
            message: context.tr('no_weights_body'),
          ),
          PrimaryButton(
            context.tr('weigh_in'),
            icon: Icons.monitor_weight_rounded,
            onPressed: _weighIn,
          ),
          const SizedBox(height: Gap.sm),
          SoftButton(
            context.tr('enter_weight'),
            icon: Icons.edit_outlined,
            onPressed: _addManual,
          ),
        ] else ...[
          ..._grouped(readings),
          if (_next != null)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: Gap.md),
              child: _more
                  ? const Center(child: CircularProgressIndicator())
                  : SoftButton(
                      context.tr('load_older'),
                      icon: Icons.history_rounded,
                      onPressed: _loadMore,
                    ),
            )
          else
            Padding(
              padding: const EdgeInsets.symmetric(vertical: Gap.md),
              child: Center(
                child: Text(
                  context.tr('n_weights_total', {'n': readings.length}),
                  style: context.text.labelSmall,
                ),
              ),
            ),
        ],
      ],
    );
  }

  /// One group per calendar day.
  List<Widget> _grouped(List<WeightReading> readings) {
    final loc = MaterialLocalizations.of(context);
    final days = <DateTime, List<WeightReading>>{};
    for (final r in readings) {
      days
          .putIfAbsent(DateTime(r.at.year, r.at.month, r.at.day), () => [])
          .add(r);
    }
    final n = DateTime.now();
    final today = DateTime(n.year, n.month, n.day);
    return [
      for (final MapEntry(key: day, value: list) in days.entries)
        SettingsGroup(
          day == today ? context.tr('today') : loc.formatFullDate(day),
          [for (final r in list) WeightRow(r)],
        ),
    ];
  }
}

/// One weight: the value, its height and BMI, where it came from and when.
class WeightRow extends StatelessWidget {
  const WeightRow(this.r, {super.key});
  final WeightReading r;

  @override
  Widget build(BuildContext context) {
    final bmi = r.bmi;
    final detail = [
      context.tr('source_${r.source}'),
      if (r.heightCm != null)
        '${context.tr('height')} ${cmText(r.heightCm!)} cm',
      if (bmi != null) '${context.tr('bmi')} ${bmi.toStringAsFixed(1)}',
    ].join(' · ');
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: Gap.lg, vertical: Gap.md),
      child: Row(
        children: [
          IconCircle(
            r.fromScale ? Icons.monitor_weight_rounded : Icons.edit_outlined,
            size: 38,
          ),
          const SizedBox(width: Gap.md + 2),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text.rich(
                  TextSpan(
                    children: [
                      TextSpan(
                        text: kgText(r.kg),
                        style: context.text.titleLarge,
                      ),
                      TextSpan(text: ' kg', style: context.text.labelSmall),
                    ],
                  ),
                ),
                Text(
                  detail,
                  style: context.text.bodyMedium,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
              ],
            ),
          ),
          const SizedBox(width: Gap.sm),
          Text(timeLabel(context, r.at), style: context.text.labelMedium),
        ],
      ),
    );
  }
}

/// Opens the manual entry. Returns the saved reading (already added to [WeightData]),
/// or null when the patient cancels.
Future<WeightReading?> showManualWeightSheet(BuildContext context) async {
  final saved = await showModalBottomSheet<WeightReading>(
    context: context,
    isScrollControlled: true,
    // never under the status bar, also when the keyboard pushes the sheet up
    useSafeArea: true,
    builder: (_) => ManualWeightSheet(
      initialHeightCm: AppScope.read<WeightData>(context).lastHeightCm,
    ),
  );
  if (saved != null && context.mounted) {
    AppScope.read<WeightData>(context).add(saved);
    showSnack(context, context.tr('weight_saved'));
  }
  return saved;
}

/// What to tell the patient when a weight could not be saved: short, and saying the
/// reading is kept so they can try again.
String weightSaveErrorText(BuildContext context, Object error) =>
    error is AppException && error.isNetwork
    ? context.tr('weight_not_saved_offline')
    : errorText(context, error);

/// A compact, one-line error under a weight form (not a large banner). Read out by
/// screen readers when it appears.
class WeightSaveError extends StatelessWidget {
  const WeightSaveError(this.message, {super.key});
  final String message;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Semantics(
      liveRegion: true,
      child: Padding(
        padding: const EdgeInsets.only(bottom: Gap.sm),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(Icons.error_outline_rounded, size: 18, color: p.critical),
            const SizedBox(width: Gap.sm),
            Expanded(
              child: Text(
                message,
                key: const ValueKey('weight-save-error'),
                style: context.text.bodyMedium!.copyWith(
                  fontSize: 13,
                  color: p.ink,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Keeps a number field to a decimal number without ever dropping what the patient
/// typed: a decimal comma (`,`, Arabic `٫`) becomes a point and Arabic-Indic digits
/// become 0-9, so "56,5" stays 56.5 (it never turns into 565). Other characters are
/// not accepted.
class DecimalInputFormatter extends TextInputFormatter {
  static const _digits = {
    '٠': '0',
    '١': '1',
    '٢': '2',
    '٣': '3',
    '٤': '4',
    '٥': '5',
    '٦': '6',
    '٧': '7',
    '٨': '8',
    '٩': '9',
    '۰': '0',
    '۱': '1',
    '۲': '2',
    '۳': '3',
    '۴': '4',
    '۵': '5',
    '۶': '6',
    '۷': '7',
    '۸': '8',
    '۹': '9',
  };

  /// [text] with the same value written with 0-9 and a decimal point.
  static String normalize(String text) {
    final b = StringBuffer();
    for (final ch in text.split('')) {
      if (ch == ',' || ch == '٫') {
        b.write('.');
      } else {
        b.write(_digits[ch] ?? ch);
      }
    }
    return b.toString();
  }

  @override
  TextEditingValue formatEditUpdate(
    TextEditingValue oldValue,
    TextEditingValue newValue,
  ) {
    final text = normalize(newValue.text);
    // anything else than digits and one point: refuse this keystroke, keep the value
    if (!RegExp(r'^[0-9]*\.?[0-9]*$').hasMatch(text)) return oldValue;
    return newValue.copyWith(text: text);
  }
}

/// A height field's text as a number: null when empty, NaN when not a number.
double? heightFromText(String text) {
  final t = text.trim();
  if (t.isEmpty) return null;
  return double.tryParse(t) ?? double.nan;
}

/// Manual entry: weight and height (optional, prefilled with the last one), with a BMI
/// preview. The time is set automatically to the phone's local time when the sheet
/// opens and shown (the patient never types it); a retry saves the same time, so it
/// cannot store the weight twice. Pops with the saved reading.
class ManualWeightSheet extends StatefulWidget {
  const ManualWeightSheet({super.key, this.initialHeightCm, this.now});
  final double? initialHeightCm;

  /// The current time; tests pass a fixed one.
  final DateTime Function()? now;

  @override
  State<ManualWeightSheet> createState() => _ManualWeightSheetState();
}

class _ManualWeightSheetState extends State<ManualWeightSheet> {
  final _form = GlobalKey<FormState>();
  final _kg = TextEditingController();
  late final _height = TextEditingController(
    text: widget.initialHeightCm == null ? '' : cmText(widget.initialHeightCm!),
  );

  /// When the weight was measured: now, when the sheet opened (local time; stored as
  /// a Firestore timestamp, shown in the phone's time zone).
  late final DateTime _at = _clock();
  bool _busy = false;
  String? _error;

  DateTime _clock() => (widget.now ?? DateTime.now)();

  @override
  void dispose() {
    _kg.dispose();
    _height.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (_busy || !_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final reading = WeightReading(
        id: '',
        kg: double.parse(_kg.text.trim()),
        heightCm: heightFromText(_height.text),
        at: _at,
        source: kWeightSourceManual,
      );
      // null: this very entry (same time) is already stored, e.g. an earlier try
      // reached the server before the connection dropped: it is saved, once
      final saved =
          await context.repos.weights.add(reading) ??
          reading.withId(weightReadingId(reading));
      if (!mounted) return;
      Navigator.pop(context, saved);
    } catch (e) {
      // the sheet stays open with every value as typed: Save becomes "Try again"
      if (mounted) setState(() => _error = weightSaveErrorText(context, e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final bmi = bmiOf(
      double.tryParse(_kg.text.trim()),
      heightFromText(_height.text),
    );
    final decimal = [DecimalInputFormatter()];
    const side = Gap.xl + 4;
    // Keyboard-aware: the sheet sits above the keyboard, the fields scroll, and the
    // actions stay pinned at the bottom (always visible, never under the keyboard).
    return Padding(
      padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
      child: Form(
        key: _form,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Flexible(
              child: SingleChildScrollView(
                padding: const EdgeInsets.fromLTRB(side, 0, side, Gap.md),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(
                      context.tr('enter_weight'),
                      style: context.text.headlineMedium,
                    ),
                    const SizedBox(height: Gap.xs),
                    Text(
                      context.tr('add_weight_body'),
                      style: context.text.bodyMedium,
                    ),
                    const SizedBox(height: Gap.xl),
                    TextFormField(
                      key: const ValueKey('weight-kg'),
                      controller: _kg,
                      autofocus: true,
                      keyboardType: const TextInputType.numberWithOptions(
                        decimal: true,
                      ),
                      inputFormatters: decimal,
                      onChanged: (_) => setState(() {}),
                      validator: (v) =>
                          validWeightKg(double.tryParse(v?.trim() ?? ''))
                          ? null
                          : context.tr('v_weight'),
                      decoration: InputDecoration(
                        labelText: context.tr('weight_kg'),
                        suffixText: 'kg',
                        prefixIcon: const Icon(Icons.monitor_weight_outlined),
                      ),
                    ),
                    const SizedBox(height: Gap.md),
                    TextFormField(
                      key: const ValueKey('weight-height'),
                      controller: _height,
                      keyboardType: const TextInputType.numberWithOptions(
                        decimal: true,
                      ),
                      inputFormatters: decimal,
                      onChanged: (_) => setState(() {}),
                      validator: (v) {
                        final h = heightFromText(v ?? '');
                        return h == null || validHeightCm(h)
                            ? null
                            : context.tr('v_height');
                      },
                      decoration: InputDecoration(
                        labelText: context.tr('height_cm_optional'),
                        suffixText: 'cm',
                        prefixIcon: const Icon(Icons.height_rounded),
                      ),
                    ),
                    const SizedBox(height: Gap.md),
                    // the time is set automatically: shown, not editable
                    Row(
                      key: const ValueKey('weight-time'),
                      children: [
                        Icon(
                          Icons.schedule_rounded,
                          size: 20,
                          color: context.palette.primary,
                        ),
                        const SizedBox(width: Gap.sm),
                        Expanded(
                          child: Text(
                            context.tr('weight_time_auto', {
                              'time': dateTimeLabel(context, _at),
                            }),
                            style: context.text.bodyMedium!.copyWith(
                              color: context.palette.ink,
                            ),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: Gap.md),
                    Text(
                      bmi == null
                          ? context.tr('bmi_needs_height')
                          : context.tr('bmi_preview', {
                              'bmi': bmi.toStringAsFixed(1),
                            }),
                      key: const ValueKey('bmi-preview'),
                      style: context.text.bodyLarge!.copyWith(
                        fontWeight: FontWeight.w600,
                        color: bmi == null ? context.palette.muted : null,
                      ),
                    ),
                  ],
                ),
              ),
            ),
            // pinned actions: the error (one line), then Cancel and Save side by side
            SafeArea(
              top: false,
              minimum: const EdgeInsets.only(bottom: Gap.md),
              child: Padding(
                padding: const EdgeInsets.fromLTRB(side, Gap.sm, side, 0),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    if (_error != null) WeightSaveError(_error!),
                    if (_busy)
                      const Padding(
                        padding: EdgeInsets.only(bottom: Gap.sm),
                        child: LinearProgressIndicator(),
                      ),
                    Row(
                      children: [
                        TextButton(
                          onPressed: _busy
                              ? null
                              : () => Navigator.pop(context),
                          style: TextButton.styleFrom(
                            minimumSize: const Size(96, 56),
                          ),
                          child: Text(context.tr('cancel')),
                        ),
                        const SizedBox(width: Gap.sm),
                        Expanded(
                          child: PrimaryButton(
                            context.tr(
                              _busy
                                  ? 'saving'
                                  : _error != null
                                  ? 'retry'
                                  : 'save',
                            ),
                            onPressed: _busy ? null : _save,
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
