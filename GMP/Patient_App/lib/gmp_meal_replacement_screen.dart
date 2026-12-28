import 'package:flutter/material.dart';

import 'app_error.dart';
import 'common.dart';
import 'gmp_meal_plan.dart';
import 'l10n.dart';
import 'theme.dart';

/// Replace ONE meal of the active plan. The patient chooses; the GMP Backend decides.
///
/// * Suggested meals come from the backend already checked (allergies, restrictions, portion, targets, rules).
/// * A meal the patient picks is sent to the backend for a full check; the screen shows the calculated portion,
///   the nutrition and the result. Only a meal that fits can be confirmed, and confirming is checked again by the
///   backend. Nothing is calculated or decided in the app, and only friendly code-mapped texts are shown.
class GmpMealReplacementScreen extends StatefulWidget {
  const GmpMealReplacementScreen({
    super.key,
    required this.service,
    required this.planId,
    required this.dayIndex,
    required this.meal,
    this.newRequestId = newGmpRequestId,
  });

  final GmpMealPlanService service;
  final String planId;
  final int dayIndex; // 1-based
  final GmpMeal meal;
  final String Function() newRequestId;

  @override
  State<GmpMealReplacementScreen> createState() => _GmpMealReplacementScreenState();
}

class _GmpMealReplacementScreenState extends State<GmpMealReplacementScreen> {
  bool _loading = true, _busy = false;
  String? _message; // l10n key
  List<GmpReplacementMeal> _meals = const [];
  List<GmpAssessmentEntry> _suggested = const [];
  final Map<String, ({String en, String? ar})> _names = {};
  final Set<String> _seen = {};
  GmpAssessmentEntry? _result;
  List<GmpAssessmentEntry> _alternatives = const [];

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _message = null;
    });
    try {
      final meals = await widget.service.replacementMeals(widget.planId, widget.dayIndex, widget.meal.slotId);
      final options = await widget.service.replacementOptions(widget.planId, widget.dayIndex, widget.meal.slotId,
          exclude: _seen.toList());
      if (!mounted) return;
      setState(() {
        _meals = meals;
        _suggested = options.alternatives;
        _names.addAll(options.names);
      });
    } on AppException catch (e) {
      if (mounted) setState(() => _message = e.key);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _assess(String templateId) async {
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      final r = await widget.service.assessReplacement(widget.planId, widget.dayIndex, widget.meal.slotId, templateId);
      if (!mounted) return;
      setState(() {
        _names.addAll(r.names);
        _result = r.chosen;
        _alternatives = r.alternatives;
        _seen.add(templateId);
      });
    } on AppException catch (e) {
      if (mounted) setState(() => _message = e.key);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _show(GmpAssessmentEntry e) => setState(() {
    _result = e;
    _alternatives = const [];
    final id = e.assessment.templateId;
    if (id != null) _seen.add(id);
  });

  void _tryAnother() {
    setState(() {
      _result = null;
      _alternatives = const [];
    });
    _load();
  }

  Future<void> _confirm(GmpAssessmentEntry e) async {
    final id = e.assessmentId;
    if (id == null) return;
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      final out = await widget.service.confirmReplacement(widget.planId, widget.newRequestId(), id);
      if (!mounted) return;
      switch (out) {
        case GmpReplaced(:final plan):
          Navigator.of(context).pop(plan);
          return;
        case GmpReplacementRefused(:final code, :final fresh):
          setState(() {
            _message = switch (code) {
              'assessment_expired' => 'gmp_rep_expired',
              'assessment_invalid' => fresh != null ? 'gmp_rep_changed' : 'gmp_rep_blocked',
              _ => 'gmp_rep_unsuitable_now',
            };
            _result = fresh;
          });
        case GmpReplacementBlocked():
          setState(() {
            _message = 'gmp_rep_blocked';
            _result = null;
          });
        case GmpReplacementRetryLater():
          setState(() => _message = 'gmp_retry_later');
      }
    } on AppException catch (e) {
      if (mounted) setState(() => _message = e.key);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String _name(BuildContext context, String? templateId, String? fallback) {
    final n = templateId == null ? null : _names[templateId];
    final isAr = Localizations.localeOf(context).languageCode == 'ar';
    if (n != null) return isAr && n.ar != null ? n.ar! : n.en;
    return fallback ?? templateId ?? '';
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text(context.tr('gmp_rep_title'))),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : ListView(
              padding: const EdgeInsets.all(Gap.page),
              children: [
                if (_message != null) ...[
                  Text(context.tr(_message!), key: const Key('gmp_rep_message')),
                  const SizedBox(height: Gap.md),
                ],
                if (_busy) const LinearProgressIndicator(),
                if (_result != null) ..._resultView(context, _result!) else ..._chooser(context),
              ],
            ),
    );
  }

  List<Widget> _chooser(BuildContext context) {
    final isAr = Localizations.localeOf(context).languageCode == 'ar';
    return [
      SectionTitle(context.tr('gmp_rep_suggested')),
      if (_suggested.isEmpty)
        Text(context.tr('gmp_rep_none'), key: const Key('gmp_rep_none'))
      else
        for (final e in _suggested)
          ListTile(
            key: Key('gmp_rep_suggested_${e.assessment.templateId}'),
            contentPadding: EdgeInsets.zero,
            title: Text(_name(context, e.assessment.templateId, e.assessment.nameEn)),
            subtitle: Text(_summary(context, e.assessment.mealTotals)),
            trailing: const Icon(Icons.chevron_right_rounded),
            onTap: _busy ? null : () => _show(e),
          ),
      const SizedBox(height: Gap.lg),
      SectionTitle(context.tr('gmp_rep_choose')),
      for (final m in _meals.where((m) => !m.current))
        ListTile(
          key: Key('gmp_rep_meal_${m.templateId}'),
          contentPadding: EdgeInsets.zero,
          title: Text(isAr && m.nameAr != null ? m.nameAr! : m.nameEn),
          subtitle: m.sameCategory ? null : Text(context.tr('gmp_rep_other_time')),
          trailing: const Icon(Icons.chevron_right_rounded),
          onTap: _busy ? null : () => _assess(m.templateId),
        ),
    ];
  }

  List<Widget> _resultView(BuildContext context, GmpAssessmentEntry e) {
    final a = e.assessment;
    final scheme = Theme.of(context).colorScheme;
    final fits = a.suitable && e.assessmentId != null;
    return [
      Text(_name(context, a.templateId, a.nameEn), style: context.text.titleMedium, key: const Key('gmp_rep_name')),
      const SizedBox(height: Gap.sm),
      Row(
        key: Key(fits ? 'gmp_rep_fits' : 'gmp_rep_not_fits'),
        children: [
          Icon(fits ? Icons.check_circle_rounded : Icons.info_rounded, color: fits ? scheme.primary : scheme.error),
          const SizedBox(width: Gap.sm),
          Expanded(child: Text(context.tr(fits ? 'gmp_rep_fits' : a.status == 'cannot_assess'
              ? 'gmp_rep_cannot' : 'gmp_rep_not_fits'))),
        ],
      ),
      if (!fits) ...[
        const SizedBox(height: Gap.sm),
        for (final m in reasonMessages(context, a.reasons)) Text('• $m'),
      ],
      if (a.items.isNotEmpty) ...[
        const SizedBox(height: Gap.md),
        SectionTitle(context.tr('gmp_rep_portion')),
        for (final it in a.items) Text('${it.nameEn} — ${_amount(it.amount)} ${it.unit}'),
        const SizedBox(height: Gap.md),
        SectionTitle(context.tr('gmp_rep_nutrition')),
        _NutritionTable(totals: a.mealTotals, checks: a.mealCheck, key: const Key('gmp_rep_meal_table')),
        if (a.dayTotals.isNotEmpty) ...[
          const SizedBox(height: Gap.md),
          SectionTitle(context.tr('gmp_rep_day')),
          _NutritionTable(totals: a.dayTotals, checks: a.dayCheck, key: const Key('gmp_rep_day_table')),
        ],
        if (a.notes.contains('fiber_not_targeted') || a.notes.contains('fiber_not_available_not_targeted'))
          Text(context.tr('gmp_rep_fibre_no_target'), style: context.text.bodySmall),
        if (a.notes.contains('contains_estimated_values') ||
            a.notes.contains('contains_values_without_stated_derivation'))
          Text(context.tr('gmp_rep_estimated'), style: context.text.bodySmall, key: const Key('gmp_rep_estimated')),
      ],
      const SizedBox(height: Gap.lg),
      if (fits)
        PrimaryButton(
          context.tr('gmp_rep_confirm'),
          key: const Key('gmp_rep_confirm'),
          onPressed: _busy ? null : () => _confirm(e),
        ),
      if (_alternatives.isNotEmpty) ...[
        const SizedBox(height: Gap.md),
        SectionTitle(context.tr('gmp_rep_alternatives')),
        for (final alt in _alternatives)
          ListTile(
            key: Key('gmp_rep_alt_${alt.assessment.templateId}'),
            contentPadding: EdgeInsets.zero,
            title: Text(_name(context, alt.assessment.templateId, alt.assessment.nameEn)),
            subtitle: Text(_summary(context, alt.assessment.mealTotals)),
            trailing: const Icon(Icons.chevron_right_rounded),
            onTap: _busy ? null : () => _show(alt),
          ),
      ] else if (!fits) ...[
        const SizedBox(height: Gap.sm),
        Text(context.tr('gmp_rep_none'), key: const Key('gmp_rep_none')),
      ],
      const SizedBox(height: Gap.sm),
      SoftButton(context.tr('gmp_rep_try_another'), key: const Key('gmp_rep_try_another'),
          icon: Icons.refresh_rounded, onPressed: _busy ? null : _tryAnother),
    ];
  }
}

String _amount(double v) => v == v.roundToDouble() ? v.toStringAsFixed(0) : v.toStringAsFixed(1);

String _unit(String nutrient) => nutrient == 'energy_kcal' ? 'kcal' : 'g';

/// A calculated value: exact, a range, "at least", or "Not available" (a missing value is never shown as 0).
String nutrientText(BuildContext context, GmpNutrient? n, String unit) {
  if (n == null || (!n.exact && n.upper == null && n.lower == 0)) return context.tr('gmp_rep_not_available');
  if (n.exact) return '${_amount(n.lower)} $unit';
  return n.upper == null ? '≥ ${_amount(n.lower)} $unit' : '${_amount(n.lower)}–${_amount(n.upper!)} $unit';
}

String _summary(BuildContext context, Map<String, GmpNutrient> t) =>
    '${nutrientText(context, t['energy_kcal'], 'kcal')} · ${nutrientText(context, t['carbohydrate_g'], 'g')} '
    '${context.tr('gmp_carbs')}';

/// Friendly, code-mapped explanations with the backend's calculated numbers (never the backend's English detail).
List<String> reasonMessages(BuildContext context, List<GmpReplacementReason> reasons) {
  final out = <String>[];
  for (final r in reasons) {
    final nutrient = r.nutrient == null ? '' : context.tr('gmp_n_${r.nutrient}');
    final unit = r.nutrient == null ? '' : _unit(r.nutrient!);
    final args = <String, Object>{
      'nutrient': nutrient,
      'value': r.value == null ? '' : '${_amount(r.value!)} $unit',
      'limit': r.limit == null ? '' : '${_amount(r.limit!)} $unit',
      'allergens': r.allergens.map((a) => context.tr('pi_allergen_$a')).join(', '),
    };
    final key = switch (r.code) {
      'meal_target_exceeded' || 'meal_target_not_reached' || 'day_target_exceeded' || 'day_target_not_reached' ||
      'contains_patient_allergen' || 'allergen_information_unknown' || 'restriction_not_confirmed' ||
      'nutrient_value_missing' || 'category_prohibited' || 'variety_limit_reached' || 'already_in_this_slot' ||
      'plan_needs_new_generation' || 'meal_not_in_catalogue' => 'gmp_rep_r_${r.code}',
      'category_rule_missing' || 'category_rules_not_approved' => 'gmp_rep_r_category_rule_missing',
      final c when c.startsWith('patient_') => 'gmp_rep_r_patient',
      _ => 'gmp_rep_r_other',
    };
    final text = context.tr(key, args);
    if (!out.contains(text)) out.add(text);
  }
  return out.isEmpty ? [context.tr('gmp_rep_r_other')] : out;
}

class _NutritionTable extends StatelessWidget {
  const _NutritionTable({super.key, required this.totals, required this.checks});
  final Map<String, GmpNutrient> totals;
  final List<GmpTargetCheck> checks;

  @override
  Widget build(BuildContext context) {
    final byNutrient = {for (final c in checks) c.nutrient: c};
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final k in const ['energy_kcal', 'carbohydrate_g', 'protein_g', 'fat_g', 'fiber_g'])
          Padding(
            padding: const EdgeInsets.only(bottom: Gap.xs),
            child: Row(
              key: Key('gmp_rep_row_$k'),
              children: [
                Expanded(child: Text(context.tr('gmp_n_$k'))),
                Text(nutrientText(context, totals[k], _unit(k))),
                const SizedBox(width: Gap.sm),
                Text(_check(context, byNutrient[k]), style: context.text.bodySmall),
              ],
            ),
          ),
      ],
    );
  }

  String _check(BuildContext context, GmpTargetCheck? c) {
    if (c == null || c.result == 'not_targeted') return context.tr('gmp_rep_not_targeted');
    final unit = _unit(c.nutrient);
    final range = c.minimum != null && c.maximum != null
        ? '${_amount(c.minimum!)}–${_amount(c.maximum!)} $unit'
        : c.maximum != null
        ? '≤ ${_amount(c.maximum!)} $unit'
        : '≥ ${_amount(c.minimum ?? 0)} $unit';
    return '${context.tr('gmp_rep_${c.result}')} ($range)';
  }
}
