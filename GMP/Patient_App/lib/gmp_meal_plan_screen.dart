import 'package:flutter/material.dart';

import 'app_error.dart';
import 'app_state.dart';
import 'auth.dart';
import 'common.dart';
import 'gmp_meal_plan.dart';
import 'gmp_meal_replacement_screen.dart';
import 'l10n.dart';
import 'theme.dart';
import 'time_zone_sync.dart';

/// Generate My Plan: request a meal plan, see the active plan day by day, the plan history and any generation hold.
///
/// The GMP Backend decides everything (targets, validation, glucose classification, holds); this screen only shows
/// what it answers. A refusal is never shown as a plan.
class GmpMealPlanScreen extends StatefulWidget {
  const GmpMealPlanScreen({
    super.key,
    required this.service,
    this.timeZone = deviceTimeZone,
    this.today = _today,
    this.banner,
  });

  /// The screen for the signed-in patient.
  factory GmpMealPlanScreen.forSession(BuildContext context) => GmpMealPlanScreen(
    service: GmpMealPlanService(idToken: AppScope.read<AuthSession>(context).idToken),
  );

  final GmpMealPlanService service;
  final DeviceTimeZone timeZone;
  final DateTime Function() today;

  /// Optional line shown above everything (the debug demo names its synthetic patient here).
  final Widget? banner;

  static DateTime _today() => DateTime.now();

  @override
  State<GmpMealPlanScreen> createState() => _GmpMealPlanScreenState();
}

class _GmpMealPlanScreenState extends State<GmpMealPlanScreen> {
  bool _loading = true, _requesting = false, _retryLater = false, _replaced = false, _mealReplaced = false;
  String? _error;
  int? _duration;
  String? _pendingRequestId; // reused when retrying the same request
  GmpPlan? _plan;
  GmpRefusal? _refusal;
  GmpAssessment? _refusalAssessment; // the assessment that caused [_refusal], if any
  GmpAssessment? _assessment; // the backend's assessment for the chosen duration
  bool _assessing = false, _assessmentUnavailable = false;
  int _assessToken = 0; // ignores answers for an earlier duration choice
  GmpStatus? _status;
  List<GmpVersion> _history = const [];
  int _day = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final status = await widget.service.status();
      final plan = await widget.service.activePlan();
      final history = await widget.service.history();
      if (!mounted) return;
      setState(() {
        _status = status;
        _plan = plan;
        _history = history;
        _day = 0;
      });
    } on AppException catch (e) {
      if (mounted) setState(() => _error = e.key);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _generate() async {
    final duration = _duration;
    if (duration == null) return;
    _pendingRequestId ??= newGmpRequestId();
    setState(() {
      _requesting = true;
      _refusal = null;
      _refusalAssessment = null;
      _retryLater = false;
      _replaced = false;
      _error = null;
    });
    try {
      final zone = await widget.timeZone();
      final hadPlan = _plan != null;
      final result = await widget.service.requestPlan(
        requestId: _pendingRequestId!,
        durationDays: duration,
        startDate: widget.today(),
        timeZone: zone,
      );
      if (!mounted) return;
      switch (result) {
        case GmpGenerated(:final plan):
          _pendingRequestId = null;
          setState(() {
            _plan = plan;
            _day = 0;
            _replaced = hadPlan;
          });
          await _refreshSide();
        case GmpRefused(:final refusal, :final assessment):
          _pendingRequestId = null;
          setState(() {
            _refusal = refusal;
            _refusalAssessment = assessment;
            if (assessment != null) _assessment = assessment;
          });
        case GmpOnHold():
          _pendingRequestId = null;
          await _refreshSide();
        case GmpRetryLater():
          setState(() => _retryLater = true); // same request id on retry
      }
    } on AppException catch (e) {
      if (mounted) setState(() => _error = e.key);
    } finally {
      if (mounted) setState(() => _requesting = false);
    }
  }

  /// Asks the GMP Backend (which runs the ML assessment) whether the patient's information is sufficient.
  Future<void> _assess(int? duration) async {
    final token = ++_assessToken;
    setState(() {
      _assessment = null;
      _assessmentUnavailable = false;
      _assessing = duration != null;
    });
    if (duration == null) return;
    GmpAssessment? result;
    try {
      final zone = await widget.timeZone();
      result = await widget.service.assessment(durationDays: duration, startDate: widget.today(), timeZone: zone);
    } on AppException catch (_) {
      result = null; // the backend checks again on generation; nothing is guessed here
    }
    if (!mounted || token != _assessToken) return;
    setState(() {
      _assessing = false;
      _assessment = result;
      _assessmentUnavailable = result == null;
    });
  }

  Future<void> _refreshSide() async {
    try {
      final status = await widget.service.status();
      final history = await widget.service.history();
      if (mounted) {
        setState(() {
          _status = status;
          _history = history;
        });
      }
    } on AppException catch (_) {
      // the plan itself is already shown; history refreshes on the next visit
    }
  }

  @override
  void dispose() {
    widget.service.close();
    super.dispose();
  }

  bool get _onHold => _status?.doctorEvaluationRequired == true;

  /// Opens the replacement screen for one meal; the backend checks and saves. A returned plan becomes active.
  Future<void> _replaceMeal(int dayIndex, GmpMeal meal) async {
    final plan = _plan;
    if (plan == null) return;
    final updated = await Navigator.of(context).push<GmpPlan>(MaterialPageRoute(
      builder: (_) => GmpMealReplacementScreen(
        service: widget.service, planId: plan.planId, dayIndex: dayIndex, meal: meal),
    ));
    if (updated == null || !mounted) return;
    setState(() {
      _plan = updated;
      _mealReplaced = true;
      _replaced = false;
    });
    await _refreshSide();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text(context.tr('gmp_title'))),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _error != null && _plan == null && _status == null
          ? ErrorState(message: context.tr(_error!), onRetry: _load)
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(
                padding: const EdgeInsets.all(Gap.page),
                children: [
                  if (widget.banner != null) ...[widget.banner!, const SizedBox(height: Gap.md)],
                  if (_onHold) _HoldCard(key: const Key('gmp_hold')),
                  _requestCard(context),
                  if (_error != null) ...[
                    const SizedBox(height: Gap.md),
                    Text(context.tr(_error!), key: const Key('gmp_error')),
                  ],
                  if (_retryLater) _RetryCard(onRetry: _generate),
                  if (_refusal != null) _RefusalCard(refusal: _refusal!, assessment: _refusalAssessment),
                  if (_replaced) ...[
                    const SizedBox(height: Gap.md),
                    Text(context.tr('gmp_replaced'), key: const Key('gmp_replaced')),
                  ],
                  if (_mealReplaced) ...[
                    const SizedBox(height: Gap.md),
                    Text(context.tr('gmp_rep_done'), key: const Key('gmp_meal_replaced')),
                  ],
                  const SizedBox(height: Gap.lg),
                  if (_plan != null)
                    _PlanView(
                      plan: _plan!,
                      day: _day,
                      onDay: (d) => setState(() => _day = d),
                      today: widget.today(),
                      onReplace: _onHold ? null : _replaceMeal,
                    )
                  else if (_refusal == null)
                    EmptyState(
                      icon: Icons.restaurant_menu_rounded,
                      title: context.tr('gmp_no_plan'),
                      message: context.tr('gmp_no_plan_body'),
                    ),
                  if (_history.isNotEmpty) _HistoryView(history: _history),
                ],
              ),
            ),
    );
  }

  Widget _requestCard(BuildContext context) => AppCard(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SectionTitle(context.tr('gmp_choose_duration')),
        const SizedBox(height: Gap.md),
        Wrap(
          spacing: Gap.sm,
          runSpacing: Gap.sm,
          children: [
            for (final d in kGmpDurations)
              ChoiceChip(
                key: Key('gmp_duration_$d'),
                label: Text(context.tr('gmp_days', {'n': d})),
                selected: _duration == d,
                onSelected: _requesting || _onHold
                    ? null
                    : (on) {
                        setState(() {
                          _duration = on ? d : null;
                          _pendingRequestId = null;
                          _refusal = null;
                          _refusalAssessment = null;
                        });
                        _assess(on ? d : null);
                      },
              ),
          ],
        ),
        if (_duration != null && !_onHold && _refusal == null) ...[
          const SizedBox(height: Gap.md),
          if (_assessing)
            Text(context.tr('gmp_assess_checking'), key: const Key('gmp_assessing'))
          else if (_assessmentUnavailable)
            Text(context.tr('gmp_assess_unavailable'), key: const Key('gmp_assessment_unavailable'))
          else if (_assessment != null)
            _AssessmentView(assessment: _assessment!),
        ],
        const SizedBox(height: Gap.lg),
        if (_requesting)
          Row(
            children: [
              const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2)),
              const SizedBox(width: Gap.md),
              Expanded(child: Text(context.tr('gmp_generating'))),
            ],
          )
        else
          PrimaryButton(
            context.tr('gmp_generate'),
            key: const Key('gmp_generate'),
            icon: Icons.auto_awesome_rounded,
            onPressed: _duration == null || _onHold || _assessing || _assessment?.proceed == false ? null : _generate,
          ),
      ],
    ),
  );
}

class _HoldCard extends StatelessWidget {
  const _HoldCard({super.key});

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: Gap.lg),
    child: AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(Icons.pause_circle_rounded, color: Theme.of(context).colorScheme.error),
              const SizedBox(width: Gap.sm),
              Expanded(child: Text(context.tr('gmp_hold_title'), style: context.text.titleMedium)),
            ],
          ),
          const SizedBox(height: Gap.sm),
          Text(context.tr('gmp_hold_body')),
        ],
      ),
    ),
  );
}

class _RetryCard extends StatelessWidget {
  const _RetryCard({required this.onRetry});
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: Gap.md),
    child: AppCard(
      key: const Key('gmp_retry_later'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(context.tr('gmp_retry_later')),
          const SizedBox(height: Gap.md),
          SoftButton(context.tr('gmp_retry'), onPressed: onRetry, icon: Icons.refresh_rounded),
        ],
      ),
    ),
  );
}

class _RefusalCard extends StatelessWidget {
  const _RefusalCard({required this.refusal, this.assessment});
  final GmpRefusal refusal;
  final GmpAssessment? assessment;

  @override
  Widget build(BuildContext context) {
    // Only friendly, code-mapped texts are shown: never the backend's technical detail.
    final a = assessment;
    return Padding(
      padding: const EdgeInsets.only(top: Gap.md),
      child: AppCard(
        key: const Key('gmp_refusal'),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(context.tr('gmp_refused_title'), style: context.text.titleMedium),
            const SizedBox(height: Gap.sm),
            if (a != null)
              _AssessmentView(assessment: a, showTitle: false)
            else ...[
              for (final m in _messages(context, codes: [for (final r in refusal.reasons) r.code]))
                _Bullet(m),
              if (refusal.missingFields.isNotEmpty)
                _Bullet(context.tr('gmp_assess_optional', {'fields': _fieldList(context, refusal.missingFields)})),
            ],
          ],
        ),
      ),
    );
  }
}

class _Bullet extends StatelessWidget {
  const _Bullet(this.text);
  final String text;

  @override
  Widget build(BuildContext context) =>
      Padding(padding: const EdgeInsets.only(bottom: Gap.xs), child: Text('• $text'));
}

/// The assessment fields the app has patient-friendly labels for; anything else is "other information".
const _knownFields = {
  'allergies', 'diabetes_type', 'nutrition_targets', 'date_of_birth', 'sex', 'height', 'weight', 'conditions',
  'medications', 'dietary_restrictions', 'glucose_readings', 'confirmed_meals',
};

String _fieldLabel(BuildContext context, String field) =>
    context.tr(_knownFields.contains(field) ? 'gmp_field_$field' : 'gmp_field_other');

String _fieldList(BuildContext context, Iterable<String> fields) =>
    {for (final f in fields) _fieldLabel(context, f)}.join(context.isArabic ? '، ' : ', ');

extension on BuildContext {
  bool get isArabic => Localizations.localeOf(this).languageCode == 'ar';
}

/// The friendly message for a refusal / blocking code (the code decides; the text is never the backend's detail).
String _codeKey(String code) => switch (code) {
  'allergy_information_missing' || 'diabetes_type_missing' || 'required_patient_data_missing' ||
  'dietary_restrictions_unknown' || 'conditions_unknown' || 'medications_unknown' ||
  'targets_missing' => 'gmp_assess_missing_generic',
  'patient_data_invalid' => 'gmp_assess_invalid_generic',
  'targets_not_approved' => 'gmp_assess_targets_pending',
  'targets_invalid' || 'targets_incomplete_for_slots' => 'gmp_assess_targets_review',
  'targets_not_effective' => 'gmp_assess_targets_dates',
  'policy_not_approved' || 'catalogue_not_approved' || 'templates_not_approved' || 'condition_rule_not_approved' ||
  'medication_rule_not_approved' || 'estimated_portions_not_accepted' => 'gmp_assess_rules_pending',
  'diabetes_type_not_eligible' => 'gmp_assess_not_eligible',
  'no_candidate_for_slot' || 'no_valid_day' || 'search_limit_reached' || 'validation_failed' => 'gmp_refusal_no_meals',
  _ => 'gmp_assess_other',
};

/// De-duplicated friendly messages for blocking [codes]; missing / invalid ones list the [items]' field names.
List<String> _messages(BuildContext context, {required List<String> codes, List<GmpAssessmentItem> items = const []}) {
  final out = <String>[];
  final missing = [for (final i in items) if (i.requirement == 'required' && i.status == 'missing') i.field];
  final invalid = [
    for (final i in items)
      if (i.requirement == 'required' && i.status == 'invalid' && i.field != 'nutrition_targets') i.field,
  ];
  if (missing.isNotEmpty) out.add(context.tr('gmp_assess_missing', {'fields': _fieldList(context, missing)}));
  if (invalid.isNotEmpty) out.add(context.tr('gmp_assess_invalid', {'fields': _fieldList(context, invalid)}));
  for (final code in codes) {
    var key = _codeKey(code);
    if (key == 'gmp_assess_missing_generic' && missing.isNotEmpty) continue;
    if (key == 'gmp_assess_invalid_generic') {
      if (invalid.isNotEmpty) continue;
      key = 'gmp_assess_other';
    }
    final text = context.tr(key);
    if (!out.contains(text)) out.add(text);
  }
  return out;
}

/// Shows the ML assessment computed by the GMP Backend. Nothing is decided here: the backend's `proceed`, items
/// and blocking codes are only translated into patient-friendly sentences.
class _AssessmentView extends StatelessWidget {
  const _AssessmentView({required this.assessment, this.showTitle = true});
  final GmpAssessment assessment;
  final bool showTitle;

  @override
  Widget build(BuildContext context) {
    final a = assessment;
    final optional = [for (final w in a.warnings) w.field];
    final blocking = _messages(context, codes: a.blockingCodes, items: a.items);
    final scheme = Theme.of(context).colorScheme;
    return Column(
      key: Key(a.proceed ? 'gmp_assessment_ok' : 'gmp_assessment_blocked'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (showTitle) ...[
          Text(context.tr('gmp_assess_title'), style: context.text.labelLarge),
          const SizedBox(height: Gap.xs),
        ],
        if (a.proceed)
          Row(
            children: [
              Icon(Icons.check_circle_rounded, color: scheme.primary, size: 20),
              const SizedBox(width: Gap.sm),
              Expanded(child: Text(context.tr('gmp_assess_ok'))),
            ],
          )
        else ...[
          if (showTitle)
            Row(
              children: [
                Icon(Icons.info_rounded, color: scheme.error, size: 20),
                const SizedBox(width: Gap.sm),
                Expanded(child: Text(context.tr('gmp_assess_blocked'))),
              ],
            ),
          const SizedBox(height: Gap.xs),
          for (final m in blocking.isEmpty ? [context.tr('gmp_assess_other')] : blocking) _Bullet(m),
          Text(context.tr('gmp_assess_update_hint'), style: context.text.bodySmall),
        ],
        if (optional.isNotEmpty) ...[
          const SizedBox(height: Gap.xs),
          Text(
            context.tr('gmp_assess_optional', {'fields': _fieldList(context, optional)}),
            key: const Key('gmp_assessment_optional'),
            style: context.text.bodySmall,
          ),
        ],
      ],
    );
  }
}

final RegExp _arabicScript = RegExp(r'[\u0600-\u06FF]');

/// Text that came from the server (meal names, disclaimers): it keeps the direction of its own script, so an English
/// sentence is not mis-punctuated in the Arabic (RTL) layout, but is aligned with the layout's reading edge like the
/// surrounding lines.
Widget _serverText(BuildContext context, String s, {Key? key, TextStyle? style}) => Text(
  s,
  key: key,
  style: style,
  textDirection: _arabicScript.hasMatch(s) ? TextDirection.rtl : TextDirection.ltr,
  textAlign: Directionality.of(context) == TextDirection.rtl ? TextAlign.right : TextAlign.left,
);

String _amount(double v) => v == v.roundToDouble() ? v.toStringAsFixed(0) : v.toStringAsFixed(1);

String _nutrient(BuildContext context, GmpNutrient? n, String unit) {
  if (n == null) return context.tr('gmp_unknown');
  if (n.exact) return '${_amount(n.lower)} $unit';
  return n.upper == null ? '≥ ${_amount(n.lower)} $unit' : '${_amount(n.lower)}–${_amount(n.upper!)} $unit';
}

class _PlanView extends StatelessWidget {
  const _PlanView({required this.plan, required this.day, required this.onDay, required this.today, this.onReplace});
  final GmpPlan plan;
  final int day;
  final ValueChanged<int> onDay;
  final DateTime today;

  /// Null while plan changes are paused (hold). Past days are never offered.
  final Future<void> Function(int dayIndex, GmpMeal meal)? onReplace;

  @override
  Widget build(BuildContext context) {
    final loc = MaterialLocalizations.of(context);
    final d = plan.days[day];
    final isAr = Localizations.localeOf(context).languageCode == 'ar';
    final todayDate = DateTime(today.year, today.month, today.day);
    final canReplace = onReplace != null && !DateTime(d.date.year, d.date.month, d.date.day).isBefore(todayDate);
    return Column(
      key: const Key('gmp_plan'),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Expanded(
              child: Text(
                '${context.tr('gmp_active')} · ${context.tr('gmp_days', {'n': plan.durationDays})}',
                style: context.text.titleMedium,
              ),
            ),
            if (plan.validated) StatusPill(context.tr('gmp_validated'), Theme.of(context).colorScheme.primary,
                icon: Icons.verified_rounded),
          ],
        ),
        Text('${loc.formatMediumDate(plan.startDate)} – ${loc.formatMediumDate(plan.endDate)}'),
        const SizedBox(height: Gap.md),
        SizedBox(
          height: 44,
          child: ListView.separated(
            scrollDirection: Axis.horizontal,
            itemCount: plan.days.length,
            separatorBuilder: (_, _) => const SizedBox(width: Gap.sm),
            itemBuilder: (_, i) => ChoiceChip(
              key: Key('gmp_day_$i'),
              label: Text(context.tr('gmp_day', {'n': i + 1})),
              selected: i == day,
              onSelected: (_) => onDay(i),
            ),
          ),
        ),
        const SizedBox(height: Gap.md),
        for (final m in d.meals)
          Padding(
            padding: const EdgeInsets.only(bottom: Gap.md),
            child: AppCard(
              key: Key('gmp_meal_${m.slotId}'),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(child: Text(context.tr('meal_${m.mealType}'), style: context.text.titleSmall)),
                      StatusPill(
                        context.tr(m.replacedByPatient ? 'gmp_rep_replaced_badge' : 'gmp_origin_${m.origin}'),
                        Theme.of(context).colorScheme.secondary,
                      ),
                    ],
                  ),
                  if (m.nameEn != null) ...[
                    const SizedBox(height: Gap.xs),
                    _serverText(
                      context,
                      isAr && m.nameAr != null ? m.nameAr! : m.nameEn!,
                      key: Key('gmp_meal_name_${m.slotId}'),
                      style: context.text.bodyLarge?.copyWith(fontWeight: FontWeight.w600),
                    ),
                  ],
                  const SizedBox(height: Gap.sm),
                  for (final it in m.items)
                    Text('${isAr && it.nameAr != null ? it.nameAr! : it.nameEn} — ${_amount(it.amount)} ${it.unit}'),
                  const SizedBox(height: Gap.sm),
                  Text(
                    '${_nutrient(context, m.totals['energy_kcal'], context.tr('gmp_kcal'))} · '
                    '${_nutrient(context, m.totals['carbohydrate_g'], 'g ${context.tr('gmp_carbs')}')}',
                    style: context.text.bodySmall,
                  ),
                  if (canReplace)
                    Align(
                      alignment: AlignmentDirectional.centerEnd,
                      child: TextButton.icon(
                        key: Key('gmp_replace_${m.slotId}'),
                        icon: const Icon(Icons.swap_horiz_rounded),
                        label: Text(context.tr('gmp_replace')),
                        onPressed: () => onReplace!(d.index, m),
                      ),
                    ),
                ],
              ),
            ),
          ),
        Text(
          '${context.tr('gmp_day_total')}: ${_nutrient(context, d.totals['energy_kcal'], context.tr('gmp_kcal'))} · '
          '${_nutrient(context, d.totals['carbohydrate_g'], 'g ${context.tr('gmp_carbs')}')}',
          key: const Key('gmp_day_total'),
        ),
        const SizedBox(height: Gap.md),
        if (plan.missing.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(bottom: Gap.sm),
            child: Text(
              context.tr('gmp_plan_notes', {'fields': _fieldList(context, [for (final m in plan.missing) m.split(':').first.trim()])}),
              key: const Key('gmp_plan_notes'),
              style: context.text.bodySmall,
            ),
          ),
        // Server text keeps its own direction, so an English sentence is not mis-punctuated in the Arabic (RTL) layout.
        for (final x in plan.disclaimers)
          _serverText(context, x, style: context.text.bodySmall),
      ],
    );
  }
}

class _HistoryView extends StatelessWidget {
  const _HistoryView({required this.history});
  final List<GmpVersion> history;

  @override
  Widget build(BuildContext context) {
    final loc = MaterialLocalizations.of(context);
    return Padding(
      padding: const EdgeInsets.only(top: Gap.lg),
      child: Column(
        key: const Key('gmp_history'),
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SectionTitle(context.tr('gmp_history')),
          for (final v in history)
            ListTile(
              contentPadding: EdgeInsets.zero,
              title: Text('${loc.formatMediumDate(v.start)} – ${loc.formatMediumDate(v.end)}'),
              subtitle: v.trigger == 'critical_glucose_regeneration'
                  ? Text(context.tr('gmp_glucose_update'))
                  : v.trigger == 'patient_meal_replacement'
                  ? Text(context.tr('gmp_rep_history'))
                  : null,
              trailing: StatusPill(
                context.tr('gmp_status_${v.status}'),
                v.status == 'active' ? Theme.of(context).colorScheme.primary : Theme.of(context).colorScheme.outline,
              ),
            ),
        ],
      ),
    );
  }
}
