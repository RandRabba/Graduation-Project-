import 'package:flutter/material.dart';
import 'common.dart';
import 'doses.dart';
import 'firestore_prescriptions.dart';
import 'l10n.dart';
import 'models.dart';
import 'repositories.dart';
import 'theme.dart';

const _frequencies = {
  'once_daily',
  'twice_daily',
  'three_times_daily',
  'weekly',
  'as_needed',
};
const _routes = {'oral', 'subcutaneous'};

/// The medications the doctor prescribed: the doses to take today (ticked when taken), the ones to take now, then
/// the earlier ones. The medications themselves are read only.
class MyMedicationsScreen extends StatefulWidget {
  const MyMedicationsScreen({super.key});

  @override
  State<MyMedicationsScreen> createState() => _MyMedicationsScreenState();
}

class _MyMedicationsScreenState extends State<MyMedicationsScreen> {
  List<Prescription> _items = const [];
  bool _loading = true;
  Object? _error;

  /// The day the screen was loaded for (the doses taken are those of this day), the doses taken, the doses being
  /// saved, and the error of loading the doses taken (the medications still show without them).
  DateTime _day = DateTime.now();
  Set<String> _taken = {};
  final _saving = <String>{};
  Object? _doseError;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final repos = context.repos;
    final day = DateTime.now();
    setState(() {
      _loading = true;
      _error = null;
      _doseError = null;
      _day = day;
    });
    try {
      final items = await repos.prescriptions.list();
      if (mounted) setState(() => _items = items);
      try {
        final taken = await repos.doses.takenOn(day);
        if (mounted) setState(() => _taken = taken);
      } catch (e) {
        if (mounted) setState(() => _doseError = e);
      }
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  /// Marks a dose as taken (or not taken). The tick shows at once and goes back when saving fails.
  Future<void> _toggle(DoseSlot slot, bool value) async {
    final repo = context.repos.doses;
    setState(() {
      _saving.add(slot.key);
      value ? _taken.add(slot.key) : _taken.remove(slot.key);
    });
    try {
      await repo.setTaken(slot, value);
    } catch (e) {
      if (!mounted) return;
      setState(() => value ? _taken.remove(slot.key) : _taken.add(slot.key));
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(errorText(context, e))));
    } finally {
      if (mounted) setState(() => _saving.remove(slot.key));
    }
  }

  @override
  Widget build(BuildContext context) {
    final today = _day;
    final parts = splitPrescriptions(_items, today);
    final slots = dosesDueOn(_items, today);
    return SubPage(
      title: context.tr('meds_title'),
      onRefresh: _load,
      children: [
        if (_loading)
          const LoadingState()
        else if (_error != null)
          ErrorState(message: errorText(context, _error!), onRetry: _load)
        else if (_items.isEmpty)
          EmptyState(
            icon: Icons.medication_outlined,
            title: context.tr('meds_empty'),
            message: context.tr('meds_empty_body'),
          )
        else ...[
          Padding(
            padding: const EdgeInsets.only(bottom: Gap.md),
            child: Text(
              context.tr('meds_note'),
              style: context.text.bodySmall?.copyWith(
                color: context.palette.muted,
              ),
            ),
          ),
          if (parts.current.isNotEmpty) ...[
            SectionTitle(context.tr('doses_today')),
            const SizedBox(height: Gap.sm),
            _DosesToday(
              slots: slots,
              taken: _taken,
              saving: _saving,
              error: _doseError,
              onToggle: _toggle,
              onRetry: _load,
            ),
            const SizedBox(height: Gap.lg),
            SectionTitle(context.tr('meds_current')),
            const SizedBox(height: Gap.sm),
            for (final p in parts.current) _MedicationCard(p, today),
          ],
          if (parts.previous.isNotEmpty) ...[
            SectionTitle(context.tr('meds_previous')),
            const SizedBox(height: Gap.sm),
            for (final p in parts.previous) _MedicationCard(p, today),
          ],
        ],
      ],
    );
  }
}

/// "08:00" as the phone shows a time (08:00 or 8:00 AM).
String _clockLabel(BuildContext context, String time) =>
    MaterialLocalizations.of(context).formatTimeOfDay(
      TimeOfDay(
        hour: int.parse(time.substring(0, 2)),
        minute: int.parse(time.substring(3, 5)),
      ),
    );

/// Today's doses with a tick for each one taken.
class _DosesToday extends StatelessWidget {
  const _DosesToday({
    required this.slots,
    required this.taken,
    required this.saving,
    required this.error,
    required this.onToggle,
    required this.onRetry,
  });

  final List<DoseSlot> slots;
  final Set<String> taken;
  final Set<String> saving;
  final Object? error;
  final Future<void> Function(DoseSlot slot, bool value) onToggle;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final muted = context.text.bodySmall?.copyWith(
      color: context.palette.muted,
    );
    if (slots.isEmpty) {
      return AppCard(
        padding: const EdgeInsets.all(Gap.lg),
        child: Text(context.tr('doses_none'), style: muted),
      );
    }
    final done = slots.where((s) => taken.contains(s.key)).length;
    return AppCard(
      padding: const EdgeInsets.symmetric(vertical: Gap.sm),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(Gap.lg, Gap.sm, Gap.lg, Gap.xs),
            child: Text(
              context.tr('doses_progress', {
                'done': '$done',
                'total': '${slots.length}',
              }),
              style: muted,
            ),
          ),
          if (error != null)
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: Gap.lg),
              child: Row(
                children: [
                  Expanded(
                    child: Text(context.tr('doses_load_error'), style: muted),
                  ),
                  TextButton(
                    onPressed: onRetry,
                    child: Text(context.tr('retry')),
                  ),
                ],
              ),
            ),
          for (final s in slots)
            CheckboxListTile(
              value: taken.contains(s.key),
              onChanged: saving.contains(s.key) || error != null
                  ? null
                  : (v) => onToggle(s, v ?? false),
              controlAffinity: ListTileControlAffinity.leading,
              contentPadding: const EdgeInsets.symmetric(horizontal: Gap.md),
              title: GluedText(
                '${s.drug} · ${formatDose(s.dose)} '
                '${s.unit == 'units' ? context.tr('unit_units') : s.unit}',
              ),
              subtitle: GluedText(_clockLabel(context, s.time)),
            ),
        ],
      ),
    );
  }
}

class _MedicationCard extends StatelessWidget {
  const _MedicationCard(this.p, this.today);
  final Prescription p;
  final DateTime today;

  /// The translation of a value the doctor's dashboard sends, or the value itself when it is a new one.
  static String _label(
    BuildContext context,
    Set<String> known,
    String prefix,
    String value,
  ) => known.contains(value) ? context.tr('${prefix}_$value') : value;

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final loc = MaterialLocalizations.of(context);
    final status = p.statusOn(today);
    final past = status != 'active';
    final unit = p.unit == 'units' ? context.tr('unit_units') : p.unit;
    final dose = [
      '${formatDose(p.dose)} $unit',
      if (p.frequency.isNotEmpty)
        _label(context, _frequencies, 'freq', p.frequency),
      if (p.route.isNotEmpty) _label(context, _routes, 'route', p.route),
    ].join(' · ');
    final times = [for (final t in p.times) _clockLabel(context, t)].join(' · ');
    final dates = [
      context.tr('meds_since', {'date': loc.formatMediumDate(p.start)}),
      if (p.end != null)
        context.tr('meds_until', {'date': loc.formatMediumDate(p.end!)}),
    ].join(' · ');
    final muted = context.text.bodySmall?.copyWith(color: palette.muted);
    return AppCard(
      padding: const EdgeInsets.all(Gap.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // the status goes under the name when a word would not fit beside it
          LayoutBuilder(
            builder: (context, box) {
              final style = context.text.titleMedium;
              final name = Text(p.drug, style: style);
              if (!past) return Row(children: [Expanded(child: name)]);
              final label = context.tr('meds_status_$status');
              final room = box.maxWidth - textRoom(context, label, muted).line;
              final state = Text(label, style: muted);
              return wordsFit(context, room, [(p.drug, style)])
                  ? Row(
                      children: [
                        Expanded(child: name),
                        state,
                      ],
                    )
                  : Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [name, state],
                    );
            },
          ),
          const SizedBox(height: Gap.xs),
          GluedText(dose, style: context.text.bodyLarge),
          if (times.isNotEmpty) ...[
            const SizedBox(height: Gap.xs),
            GluedText(context.tr('meds_times', {'times': times}), style: muted),
          ],
          const SizedBox(height: Gap.xs),
          Text(dates, style: muted),
        ],
      ),
    );
  }
}
