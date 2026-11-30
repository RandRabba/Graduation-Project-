import 'package:flutter/material.dart';
import 'common.dart';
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

/// The medications the doctor prescribed: the ones to take now, then the earlier ones. Read only.
class MyMedicationsScreen extends StatefulWidget {
  const MyMedicationsScreen({super.key});

  @override
  State<MyMedicationsScreen> createState() => _MyMedicationsScreenState();
}

class _MyMedicationsScreenState extends State<MyMedicationsScreen> {
  List<Prescription> _items = const [];
  bool _loading = true;
  Object? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final repo = context.repos.prescriptions;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final items = await repo.list();
      if (mounted) setState(() => _items = items);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final today = DateTime.now();
    final parts = splitPrescriptions(_items, today);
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
    final times = [
      for (final t in p.times)
        loc.formatTimeOfDay(
          TimeOfDay(
            hour: int.parse(t.substring(0, 2)),
            minute: int.parse(t.substring(3, 5)),
          ),
        ),
    ].join(' · ');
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
          Row(
            children: [
              Expanded(child: Text(p.drug, style: context.text.titleMedium)),
              if (past)
                Text(context.tr('meds_status_$status'), style: muted),
            ],
          ),
          const SizedBox(height: Gap.xs),
          Text(dose, style: context.text.bodyLarge),
          if (times.isNotEmpty) ...[
            const SizedBox(height: Gap.xs),
            Text(context.tr('meds_times', {'times': times}), style: muted),
          ],
          const SizedBox(height: Gap.xs),
          Text(dates, style: muted),
        ],
      ),
    );
  }
}
