import 'package:flutter/material.dart';

import 'app_error.dart';
import 'app_state.dart';
import 'auth.dart';
import 'common.dart';
import 'gmp_patient_info.dart';
import 'l10n.dart';
import 'theme.dart';

/// "Information for meal plans": the patient enters allergies, dietary restrictions, sex, height and weight, and
/// sees their diabetes type and nutrition targets as the backend reports them.
///
/// Every status shown comes from the System Backend (review status, provenance, and what GMP would receive). Nothing
/// is assumed: an unanswered section stays "not answered", patient-entered information is shown as waiting for the
/// doctor's review, and no approval is shown unless the backend reports one.
class GmpPatientInfoScreen extends StatefulWidget {
  const GmpPatientInfoScreen({super.key, required this.service, this.today = _today});

  /// The screen for the signed-in patient.
  factory GmpPatientInfoScreen.forSession(BuildContext context) => GmpPatientInfoScreen(
    service: PatientInfoService(idToken: AppScope.read<AuthSession>(context).idToken),
  );

  final PatientInfoService service;
  final DateTime Function() today;

  static DateTime _today() => DateTime.now();

  @override
  State<GmpPatientInfoScreen> createState() => _GmpPatientInfoScreenState();
}

class _GmpPatientInfoScreenState extends State<GmpPatientInfoScreen> {
  bool _loading = true;
  String? _error;
  PatientInfo? _info;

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
      final info = await widget.service.load();
      if (mounted) setState(() => _info = info);
    } on AppException catch (e) {
      if (mounted) setState(() => _error = e.key);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  /// Opens a form; when it saved something, reloads everything (statuses come from the backend) and confirms.
  Future<void> _edit(Widget form) async {
    final saved = await Navigator.of(context).push<bool>(MaterialPageRoute(builder: (_) => form));
    if (saved == true && mounted) {
      showSnack(context, context.tr('pi_saved'));
      await _load();
    }
  }

  @override
  Widget build(BuildContext context) {
    final info = _info;
    return SubPage(
      title: context.tr('pi_title'),
      onRefresh: _load,
      children: [
        if (_loading && info == null)
          const LoadingState(key: Key('pi_loading'))
        else if (_error != null && info == null)
          ErrorState(key: const Key('pi_error'), message: context.tr(_error!), onRetry: _load)
        else if (info != null) ...[
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(bottom: Gap.md),
              child: ErrorBanner(context.tr(_error!)),
            ),
          _Intro(),
          _allergiesCard(info),
          _restrictionsCard(info),
          _sexCard(info),
          _measurementCard(info, 'height'),
          _measurementCard(info, 'weight'),
          _DiabetesTypeCard(info.diabetesType),
          _TargetsCard(info.targets, info.gmpField('nutrition_targets')),
        ],
      ],
    );
  }

  // ------------------------------------------------------------------------------------------------- cards
  Widget _allergiesCard(PatientInfo info) {
    final s = info.allergies;
    final lines = <String>[
      if (s != null && s.confirmedNone) context.tr('pi_allergies_none'),
      if (s != null)
        for (final a in s.list('allergens'))
          _withDetails(context.tr('pi_allergen_${a['code']}'), a['details']),
      if (s != null)
        for (final o in s.strings('other_allergies')) context.tr('pi_other_item', {'text': o}),
    ];
    return _InfoCard(
      key: const Key('pi_card_allergies'),
      title: context.tr('pi_allergies'),
      lines: lines,
      status: _reviewPill(context, s),
      provenance: _provenance(context, s),
      note: _gmpNote(context, info.gmpField('allergies'), 'allergies'),
      actionKey: const Key('pi_edit_allergies'),
      action: s == null ? context.tr('pi_answer') : context.tr('pi_change'),
      onAction: () => _edit(
        _ListForm(
          kind: _ListKind.allergies,
          current: s,
          service: widget.service,
          warnReview: s != null && s.reviewStatus != 'patient_reported',
        ),
      ),
    );
  }

  Widget _restrictionsCard(PatientInfo info) {
    final s = info.restrictions;
    final lines = <String>[
      if (s != null && s.confirmedNone) context.tr('pi_restrictions_none'),
      if (s != null)
        for (final r in s.list('restrictions'))
          _withDetails(
            '${context.tr('pi_restriction_${r['code']}')} · ${context.tr('pi_kind_${r['kind']}')}',
            r['details'],
          ),
      if (s != null)
        for (final o in s.strings('other_restrictions')) context.tr('pi_other_item', {'text': o}),
    ];
    return _InfoCard(
      key: const Key('pi_card_restrictions'),
      title: context.tr('pi_restrictions'),
      lines: lines,
      status: _reviewPill(context, s),
      provenance: _provenance(context, s),
      note: _gmpNote(context, info.gmpField('dietary_restrictions'), 'restrictions'),
      actionKey: const Key('pi_edit_restrictions'),
      action: s == null ? context.tr('pi_answer') : context.tr('pi_change'),
      onAction: () => _edit(
        _ListForm(
          kind: _ListKind.restrictions,
          current: s,
          service: widget.service,
          warnReview: s != null && s.reviewStatus != 'patient_reported',
        ),
      ),
    );
  }

  Widget _sexCard(PatientInfo info) {
    final s = info.sex;
    final value = s?.data['value'];
    final p = context.palette;
    return _InfoCard(
      key: const Key('pi_card_sex'),
      title: context.tr('pi_sex'),
      lines: [if (value is String) context.tr('pi_sex_$value')],
      // sex is not reviewed by the backend: only who entered it is shown
      status: s == null
          ? StatusPill(context.tr('pi_status_missing'), p.caution)
          : StatusPill(
              context.tr(s.suppliedByRole == 'clinician' ? 'pi_status_by_team' : 'pi_status_by_you'),
              p.primary,
            ),
      provenance: _provenance(context, s),
      note: _gmpNote(context, info.gmpField('sex'), 'sex'),
      actionKey: const Key('pi_edit_sex'),
      action: s == null ? context.tr('pi_answer') : context.tr('pi_change'),
      onAction: () => _edit(_SexForm(current: value is String ? value : null, service: widget.service)),
    );
  }

  Widget _measurementCard(PatientInfo info, String kind) {
    final m = info.latest(kind);
    final p = context.palette;
    final loc = MaterialLocalizations.of(context);
    return _InfoCard(
      key: Key('pi_card_$kind'),
      title: context.tr('pi_$kind'),
      lines: [if (m != null) '${_number(m.value)} ${context.tr('pi_unit_${m.unit}')}'],
      status: m == null
          ? StatusPill(context.tr('pi_status_missing'), p.caution)
          : StatusPill(
              context.tr(m.recordedByRole == 'clinician' ? 'pi_status_by_team' : 'pi_status_by_you'),
              p.primary,
            ),
      provenance: m == null
          ? null
          : context.tr('pi_measured_on', {'date': loc.formatFullDate(m.measuredOn)}),
      note: m == null ? context.tr('pi_gmp_missing') : null,
      actionKey: Key('pi_edit_$kind'),
      action: context.tr(m == null ? 'pi_add' : 'pi_add_new'),
      onAction: () => _edit(_MeasurementForm(kind: kind, service: widget.service, today: widget.today)),
    );
  }

  static String _withDetails(String label, Object? details) =>
      details is String && details.trim().isNotEmpty ? '$label — ${details.trim()}' : label;
}

String _number(double v) => v == v.roundToDouble() ? v.toStringAsFixed(0) : '$v';

/// The review status of a section, exactly as the backend reports it.
Widget _reviewPill(BuildContext context, PiSection? s) {
  final p = context.palette;
  return switch (s?.reviewStatus) {
    null => StatusPill(context.tr('pi_status_missing'), p.caution),
    'patient_reported' => StatusPill(context.tr('pi_status_waiting_review'), p.caution),
    'clinician_reviewed' => StatusPill(context.tr('pi_status_reviewed'), p.normal),
    'clinician_entered' => StatusPill(context.tr('pi_status_by_team'), p.normal),
    _ => StatusPill(context.tr('pi_status_unknown'), p.muted),
  };
}

/// Who supplied it and when (and when it was reviewed), as recorded by the backend.
String? _provenance(BuildContext context, PiSection? s) {
  if (s == null) return null;
  final loc = MaterialLocalizations.of(context);
  final who = context.tr(s.suppliedByRole == 'clinician' ? 'pi_by_team' : 'pi_by_you');
  final parts = <String>[
    if (s.suppliedAt != null)
      context.tr('pi_supplied', {'who': who, 'date': loc.formatFullDate(s.suppliedAt!)})
    else
      who,
    if (s.reviewStatus == 'clinician_reviewed' && s.reviewedAt != null)
      context.tr('pi_reviewed_on', {'date': loc.formatFullDate(s.reviewedAt!)}),
  ];
  return parts.join(' · ');
}

/// What GMP would do with the field (the backend's gmp_view), in plain words.
String? _gmpNote(BuildContext context, PiGmpField f, String field) {
  if (f.status == 'not_collected') return context.tr('pi_gmp_missing');
  if (f.status == 'provided') return null;
  return switch (f.source) {
    'patient_reported_unreviewed' => context.tr('pi_gmp_needs_review'),
    'allergy_outside_supported_codes' || 'restriction_outside_supported_codes' => context.tr('pi_gmp_other'),
    'declined' => context.tr('pi_gmp_declined'),
    _ => context.tr('pi_gmp_unknown'),
  };
}

class _Intro extends StatelessWidget {
  @override
  Widget build(BuildContext context) => AppCard(
    key: const Key('pi_intro'),
    child: Text(context.tr('pi_intro'), style: context.text.bodyMedium),
  );
}

class _InfoCard extends StatelessWidget {
  const _InfoCard({
    super.key,
    required this.title,
    required this.lines,
    required this.status,
    this.provenance,
    this.note,
    this.action,
    this.actionKey,
    this.onAction,
  });
  final String title;
  final List<String> lines;
  final Widget status;
  final String? provenance, note, action;
  final Key? actionKey;
  final VoidCallback? onAction;

  @override
  Widget build(BuildContext context) => AppCard(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(
          spacing: Gap.sm,
          runSpacing: Gap.sm,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [Text(title, style: context.text.titleMedium), status],
        ),
        const SizedBox(height: Gap.sm),
        if (lines.isEmpty)
          Text(context.tr('pi_not_answered'), style: context.text.bodyMedium)
        else
          for (final l in lines) Text(l, style: context.text.bodyLarge),
        if (provenance != null) ...[
          const SizedBox(height: Gap.xs),
          Text(provenance!, style: context.text.labelSmall),
        ],
        if (note != null) ...[
          const SizedBox(height: Gap.sm),
          Text(note!, style: context.text.bodySmall?.copyWith(color: context.palette.caution)),
        ],
        if (action != null) ...[
          const SizedBox(height: Gap.md),
          Align(
            alignment: AlignmentDirectional.centerEnd,
            child: TextButton(key: actionKey, onPressed: onAction, child: Text(action!)),
          ),
        ],
      ],
    ),
  );
}

/// Diabetes type: both sources side by side, and what GMP receives. Nothing is chosen here.
class _DiabetesTypeCard extends StatelessWidget {
  const _DiabetesTypeCard(this.dt);
  final PiDiabetesType dt;

  String _label(BuildContext context, String? raw) {
    if (raw == null) return context.tr('pi_dt_not_recorded');
    final code = diabetesTypeCode(raw);
    return code == null ? context.tr('pi_dt_unrecognised', {'value': raw}) : context.tr('dt_$code');
  }

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final f = dt.field;
    // (description, pill, colour) - exactly the backend's status and source; nothing is chosen here
    final (String key, String pill, Color color) = switch ((f.status, f.source)) {
      ('provided', 'patient_app_registration') => ('pi_dt_status_yours', 'pi_dt_pill_yours', p.caution),
      ('provided', _) => ('pi_dt_status_doctor', 'pi_dt_pill_doctor', p.normal),
      ('unknown', 'conflict_patient_vs_doctor') => ('pi_dt_status_conflict', 'pi_dt_pill_conflict', p.critical),
      ('unknown', 'doctor_consultation_unrecognised') => (
        'pi_dt_status_doctor_unrecognised',
        'pi_status_unknown',
        p.critical,
      ),
      ('unknown', 'patient_app_registration') => ('pi_dt_status_yours_unrecognised', 'pi_status_unknown', p.critical),
      ('not_collected', _) => ('pi_dt_status_missing', 'pi_status_missing', p.caution),
      _ => ('pi_dt_status_unknown', 'pi_status_unknown', p.muted),
    };
    return AppCard(
      key: const Key('pi_card_diabetes_type'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Wrap(
            spacing: Gap.sm,
            runSpacing: Gap.sm,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text(context.tr('diabetes_type'), style: context.text.titleMedium),
              StatusPill(context.tr(pill), color, key: Key('pi_dt_$key')),
            ],
          ),
          const SizedBox(height: Gap.sm),
          Text(
            context.tr('pi_dt_yours', {'value': _label(context, dt.patientReported)}),
            key: const Key('pi_dt_yours'),
            style: context.text.bodyLarge,
          ),
          Text(
            context.tr('pi_dt_doctor', {'value': _label(context, dt.doctorConfirmed)}),
            key: const Key('pi_dt_doctor'),
            style: context.text.bodyLarge,
          ),
          const SizedBox(height: Gap.sm),
          Text(context.tr(key), style: context.text.bodySmall),
          const SizedBox(height: Gap.xs),
          Text(context.tr('pi_dt_where'), style: context.text.labelSmall),
        ],
      ),
    );
  }
}

/// Nutrition targets: entered and approved by the care team; read only. Status only from the backend.
class _TargetsCard extends StatelessWidget {
  const _TargetsCard(this.targets, this.field);
  final PiTargets? targets;
  final PiGmpField field;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final loc = MaterialLocalizations.of(context);
    final t = targets;
    final (String text, String pill, Color color) = switch (t?.status) {
      'approved' => (
        t!.approvedAt == null
            ? context.tr('pi_targets_approved')
            : context.tr('pi_targets_approved_on', {'date': loc.formatFullDate(t.approvedAt!)}),
        'pi_targets_pill_approved',
        p.normal,
      ),
      'pending_approval' => (context.tr('pi_targets_pending'), 'pi_targets_pill_pending', p.caution),
      _ => field.status == 'not_collected'
          ? (context.tr('pi_targets_none'), 'pi_status_missing', p.caution)
          : (context.tr('pi_targets_not_ready'), 'pi_status_unknown', p.muted),
    };
    return AppCard(
      key: const Key('pi_card_targets'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Wrap(
            spacing: Gap.sm,
            runSpacing: Gap.sm,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text(context.tr('pi_targets'), style: context.text.titleMedium),
              StatusPill(context.tr(pill), color, key: Key('pi_targets_$pill')),
            ],
          ),
          const SizedBox(height: Gap.sm),
          Text(text, style: context.text.bodyMedium),
          const SizedBox(height: Gap.xs),
          Text(context.tr('pi_targets_readonly'), style: context.text.labelSmall),
        ],
      ),
    );
  }
}

// ----------------------------------------------------------------------------------------------------- forms

/// Shared save handling for the forms: shows the backend's refusal or a network error, keeps the form open.
mixin _Saving<T extends StatefulWidget> on State<T> {
  bool saving = false;
  String? error;

  Future<void> save(Future<void> Function() action) async {
    if (saving) return;
    setState(() {
      saving = true;
      error = null;
    });
    try {
      await action();
      if (mounted) Navigator.pop(context, true);
    } on AppException catch (e) {
      if (mounted) setState(() => error = e.key);
    } finally {
      if (mounted) setState(() => saving = false);
    }
  }

  List<Widget> footer(VoidCallback? onSave) => [
    if (error != null)
      Padding(
        padding: const EdgeInsets.only(bottom: Gap.md),
        child: ErrorBanner(context.tr(error!), key: const Key('pi_form_error')),
      ),
    PrimaryButton(
      saving ? context.tr('pi_saving') : context.tr('save'),
      key: const Key('pi_save'),
      icon: Icons.check_rounded,
      onPressed: saving ? null : onSave,
    ),
  ];
}

enum _ListKind { allergies, restrictions }

/// Allergies or dietary restrictions: "none" must be chosen explicitly; otherwise at least one entry.
class _ListForm extends StatefulWidget {
  const _ListForm({required this.kind, required this.current, required this.service, required this.warnReview});
  final _ListKind kind;
  final PiSection? current;
  final PatientInfoService service;
  final bool warnReview;

  @override
  State<_ListForm> createState() => _ListFormState();
}

class _ListFormState extends State<_ListForm> with _Saving {
  bool get _allergies => widget.kind == _ListKind.allergies;
  String get _p => _allergies ? 'allergies' : 'restrictions';
  List<String> get _codes => _allergies ? kAllergenCodes : kRestrictionCodes;
  String get _listKey => _allergies ? 'allergens' : 'restrictions';
  String get _otherKey => _allergies ? 'other_allergies' : 'other_restrictions';

  /// null = not chosen yet (never preselected); true = none; false = has entries.
  bool? _none;
  final _selected = <String>{};
  final _details = <String, TextEditingController>{};
  final _kinds = <String, String?>{}; // restriction code -> preference / medical (must be chosen)
  final _other = <String>[];
  final _otherInput = TextEditingController();
  bool _tried = false;

  @override
  void initState() {
    super.initState();
    final c = widget.current;
    if (c != null) {
      _none = c.confirmedNone;
      for (final e in c.list(_listKey)) {
        final code = e['code'];
        if (code is! String || !_codes.contains(code)) continue;
        _selected.add(code);
        _details[code] = TextEditingController(text: e['details'] is String ? e['details'] as String : '');
        if (!_allergies) _kinds[code] = e['kind'] is String ? e['kind'] as String : null;
      }
      _other.addAll(c.strings(_otherKey));
    }
  }

  @override
  void dispose() {
    for (final c in _details.values) {
      c.dispose();
    }
    _otherInput.dispose();
    super.dispose();
  }

  String? get _problem {
    if (_none == null) return 'pi_err_choose';
    if (_none == true) return null;
    if (_selected.isEmpty && _other.isEmpty) return 'pi_err_${_p}_empty';
    if (!_allergies && _selected.any((c) => _kinds[c] == null)) return 'pi_err_kind';
    return null;
  }

  void _addOther() {
    final t = _otherInput.text.trim();
    if (t.isEmpty || t.length > kOtherMaxLength || _other.length >= kOtherMaxCount || _other.contains(t)) return;
    setState(() {
      _other.add(t);
      _otherInput.clear();
    });
  }

  Future<void> _save() async {
    setState(() => _tried = true);
    if (_problem != null) return;
    final none = _none == true;
    await save(() async {
      if (_allergies) {
        await widget.service.saveAllergies(
          confirmedNone: none,
          allergens: none
              ? const []
              : [
                  for (final c in _codes)
                    if (_selected.contains(c)) (code: c, details: _details[c]?.text.trim() ?? ''),
                ],
          other: none ? const [] : _other,
        );
      } else {
        await widget.service.saveRestrictions(
          confirmedNone: none,
          restrictions: none
              ? const []
              : [
                  for (final c in _codes)
                    if (_selected.contains(c)) (code: c, kind: _kinds[c]!, details: _details[c]?.text.trim() ?? ''),
                ],
          other: none ? const [] : _other,
        );
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final problem = _tried ? _problem : null;
    return SubPage(
      title: context.tr('pi_$_p'),
      children: [
        if (widget.warnReview)
          Padding(
            padding: const EdgeInsets.only(bottom: Gap.md),
            child: Text(context.tr('pi_change_needs_review'), style: context.text.bodySmall),
          ),
        AppCard(
          child: RadioGroup<bool>(
            groupValue: _none,
            onChanged: (v) => setState(() => _none = v),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                RadioListTile<bool>(
                  key: Key('pi_${_p}_none'),
                  value: true,
                  contentPadding: EdgeInsets.zero,
                  title: Text(context.tr('pi_${_p}_none')),
                ),
                RadioListTile<bool>(
                  key: Key('pi_${_p}_some'),
                  value: false,
                  contentPadding: EdgeInsets.zero,
                  title: Text(context.tr('pi_${_p}_some')),
                ),
              ],
            ),
          ),
        ),
        if (_none == false) ...[
          AppCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                for (final c in _codes) ...[
                  CheckboxListTile(
                    key: Key('pi_code_$c'),
                    value: _selected.contains(c),
                    contentPadding: EdgeInsets.zero,
                    controlAffinity: ListTileControlAffinity.leading,
                    title: Text(context.tr(_allergies ? 'pi_allergen_$c' : 'pi_restriction_$c')),
                    onChanged: (v) => setState(() {
                      if (v == true) {
                        _selected.add(c);
                        _details.putIfAbsent(c, TextEditingController.new);
                      } else {
                        _selected.remove(c);
                      }
                    }),
                  ),
                  if (_selected.contains(c)) ...[
                    if (!_allergies)
                      RadioGroup<String>(
                        groupValue: _kinds[c],
                        onChanged: (v) => setState(() => _kinds[c] = v),
                        child: Column(
                          children: [
                            for (final k in kRestrictionKinds)
                              RadioListTile<String>(
                                key: Key('pi_kind_${c}_$k'),
                                value: k,
                                dense: true,
                                contentPadding: const EdgeInsetsDirectional.only(start: Gap.xl),
                                title: Text(context.tr('pi_kind_$k')),
                              ),
                          ],
                        ),
                      ),
                    Padding(
                      padding: const EdgeInsets.only(bottom: Gap.md),
                      child: TextField(
                        key: Key('pi_details_$c'),
                        controller: _details[c],
                        maxLength: kDetailsMaxLength,
                        decoration: InputDecoration(labelText: context.tr('pi_details_optional')),
                      ),
                    ),
                  ],
                ],
              ],
            ),
          ),
          AppCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(context.tr('pi_other_title'), style: context.text.titleSmall),
                const SizedBox(height: Gap.xs),
                Text(context.tr('pi_other_note'), style: context.text.bodySmall),
                const SizedBox(height: Gap.sm),
                for (final o in _other)
                  ListTile(
                    contentPadding: EdgeInsets.zero,
                    title: Text(o),
                    trailing: IconButton(
                      tooltip: context.tr('pi_remove'),
                      icon: const Icon(Icons.close_rounded),
                      onPressed: () => setState(() => _other.remove(o)),
                    ),
                  ),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        key: const Key('pi_other_input'),
                        controller: _otherInput,
                        maxLength: kOtherMaxLength,
                        decoration: InputDecoration(labelText: context.tr('pi_other_add')),
                        onSubmitted: (_) => _addOther(),
                      ),
                    ),
                    IconButton(
                      key: const Key('pi_other_add'),
                      tooltip: context.tr('pi_other_add'),
                      icon: const Icon(Icons.add_rounded),
                      onPressed: _addOther,
                    ),
                  ],
                ),
              ],
            ),
          ),
        ],
        if (problem != null)
          Padding(
            padding: const EdgeInsets.only(bottom: Gap.md),
            child: ErrorBanner(context.tr(problem), key: const Key('pi_form_problem')),
          ),
        ...footer(_save),
      ],
    );
  }
}

/// Sex: female, male or "prefer not to say". Never preselected.
class _SexForm extends StatefulWidget {
  const _SexForm({required this.current, required this.service});
  final String? current;
  final PatientInfoService service;

  @override
  State<_SexForm> createState() => _SexFormState();
}

class _SexFormState extends State<_SexForm> with _Saving {
  late String? _value = widget.current;
  bool _tried = false;

  Future<void> _save() async {
    setState(() => _tried = true);
    final v = _value;
    if (v == null) return;
    await save(() => widget.service.saveSex(v));
  }

  @override
  Widget build(BuildContext context) => SubPage(
    title: context.tr('pi_sex'),
    children: [
      AppCard(
        child: RadioGroup<String>(
          groupValue: _value,
          onChanged: (v) => setState(() => _value = v),
          child: Column(
            children: [
              for (final v in kSexValues)
                RadioListTile<String>(
                  key: Key('pi_sex_$v'),
                  value: v,
                  contentPadding: EdgeInsets.zero,
                  title: Text(context.tr('pi_sex_$v')),
                ),
            ],
          ),
        ),
      ),
      if (_tried && _value == null)
        Padding(
          padding: const EdgeInsets.only(bottom: Gap.md),
          child: ErrorBanner(context.tr('pi_err_choose'), key: const Key('pi_form_problem')),
        ),
      ...footer(_save),
    ],
  );
}

/// A new height (cm) or weight (kg) with the day it was measured. Nothing is prefilled.
class _MeasurementForm extends StatefulWidget {
  const _MeasurementForm({required this.kind, required this.service, required this.today});
  final String kind;
  final PatientInfoService service;
  final DateTime Function() today;

  @override
  State<_MeasurementForm> createState() => _MeasurementFormState();
}

class _MeasurementFormState extends State<_MeasurementForm> with _Saving {
  final _value = TextEditingController();
  DateTime? _on;
  bool _tried = false;

  @override
  void dispose() {
    _value.dispose();
    super.dispose();
  }

  Future<void> _pickDate() async {
    final now = widget.today();
    final d = await showDatePicker(
      context: context,
      initialDate: _on ?? now,
      firstDate: DateTime(1900),
      lastDate: DateTime(now.year, now.month, now.day),
      initialEntryMode: DatePickerEntryMode.calendarOnly,
    );
    if (d != null) setState(() => _on = d);
  }

  Future<void> _save() async {
    setState(() => _tried = true);
    final v = parseMeasurement(_value.text);
    final on = _on;
    if (v == null || on == null) return;
    await save(() => widget.service.addMeasurement(kind: widget.kind, value: v, measuredOn: on));
  }

  @override
  Widget build(BuildContext context) {
    final unit = context.tr('pi_unit_${kMeasurementUnits[widget.kind]}');
    final loc = MaterialLocalizations.of(context);
    final badValue = _tried && parseMeasurement(_value.text) == null;
    final badDate = _tried && _on == null;
    return SubPage(
      title: context.tr('pi_${widget.kind}'),
      children: [
        AppCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              TextField(
                key: const Key('pi_value'),
                controller: _value,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: InputDecoration(
                  labelText: context.tr('pi_value_in', {'unit': unit}),
                  suffixText: unit,
                  errorText: badValue ? context.tr('pi_err_value') : null,
                ),
              ),
              const SizedBox(height: Gap.md),
              InkWell(
                key: const Key('pi_date'),
                borderRadius: BorderRadius.circular(Radii.md),
                onTap: _pickDate,
                child: InputDecorator(
                  decoration: InputDecoration(
                    labelText: context.tr('pi_measured_date'),
                    prefixIcon: const Icon(Icons.event_outlined),
                    errorText: badDate ? context.tr('pi_err_date') : null,
                  ),
                  child: Text(_on == null ? context.tr('not_set') : loc.formatFullDate(_on!)),
                ),
              ),
              const SizedBox(height: Gap.sm),
              Text(context.tr('pi_measurement_note'), style: context.text.bodySmall),
            ],
          ),
        ),
        ...footer(_save),
      ],
    );
  }
}
