import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app_state.dart';
import 'auth.dart';
import 'common.dart';
import 'doctor_link.dart';
import 'l10n.dart';
import 'theme.dart';

/// Profile > Link with your doctor. The patient types the code the doctor made in the dashboard;
/// the backend then links the patient to that doctor.
class DoctorLinkScreen extends StatefulWidget {
  const DoctorLinkScreen({super.key, this.service});

  /// Injected by tests. By default: the DMS backend, with the signed-in patient's token.
  final DoctorLinkService? service;

  @override
  State<DoctorLinkScreen> createState() => _DoctorLinkScreenState();
}

class _DoctorLinkScreenState extends State<DoctorLinkScreen> {
  final _form = GlobalKey<FormState>();
  final _code = TextEditingController();
  DoctorLinkService? _service;
  bool _busy = false;
  LinkResult? _done;

  DoctorLinkService get _svc =>
      _service ??= widget.service ??
          DoctorLinkService(idToken: AppScope.read<AuthSession>(context).idToken);

  @override
  void dispose() {
    _code.dispose();
    _service?.close();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_busy || !_form.currentState!.validate()) return;
    setState(() => _busy = true);
    try {
      final result = await _svc.redeem(_code.text);
      if (!mounted) return;
      setState(() {
        _done = result;
        _busy = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() => _busy = false);
      showSnack(context, errorText(context, e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final done = _done;
    return SubPage(
      title: context.tr('link_doctor_title'),
      children: [if (done == null) ..._entry(context) else ..._success(context, done)],
    );
  }

  List<Widget> _entry(BuildContext context) => [
    Padding(
      padding: const EdgeInsets.only(bottom: Gap.md),
      child: Text(
        context.tr('link_doctor_body'),
        style: context.text.bodyMedium,
      ),
    ),
    Padding(
      padding: const EdgeInsets.only(bottom: Gap.lg),
      child: Text(
        context.tr('link_doctor_privacy'),
        style: context.text.bodyMedium,
      ),
    ),
    Form(
      key: _form,
      child: TextFormField(
        controller: _code,
        enabled: !_busy,
        autofocus: true,
        autocorrect: false,
        enableSuggestions: false,
        textDirection: TextDirection.ltr, // the code reads left to right in Arabic too
        textCapitalization: TextCapitalization.characters,
        textInputAction: TextInputAction.done,
        inputFormatters: [LengthLimitingTextInputFormatter(24)],
        onFieldSubmitted: (_) => _submit(),
        validator: (v) =>
            normalizeLinkCode(v ?? '') == null ? context.tr('err_code_format') : null,
        decoration: InputDecoration(
          labelText: context.tr('link_code_label'),
          hintText: context.tr('link_code_hint'),
          prefixIcon: const Icon(Icons.vpn_key_outlined),
        ),
      ),
    ),
    const SizedBox(height: Gap.lg),
    // shown before the patient links: linking is what shares their health reports
    Container(
      key: const ValueKey('link-reports-notice'),
      padding: const EdgeInsets.all(Gap.md),
      decoration: BoxDecoration(
        color: context.palette.primarySoft,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(Icons.description_outlined, size: 20, color: context.palette.primary),
          const SizedBox(width: Gap.sm),
          Expanded(
            child: Text(
              context.tr('link_reports_notice'),
              style: context.text.bodyMedium!.copyWith(color: context.palette.ink),
            ),
          ),
        ],
      ),
    ),
    const SizedBox(height: Gap.lg),
    PrimaryButton(
      context.tr(_busy ? 'link_checking' : 'link_doctor_button'),
      icon: Icons.link_rounded,
      onPressed: _busy ? null : _submit,
    ),
  ];

  List<Widget> _success(BuildContext context, LinkResult done) {
    final name = done.doctorName.isEmpty
        ? context.tr('link_doctor_fallback')
        : done.doctorName;
    return [
      EmptyState(
        icon: Icons.verified_rounded,
        title: context.tr(done.alreadyLinked ? 'link_already' : 'link_done', {
          'name': name,
        }),
        message: context.tr('link_done_body'),
      ),
      PrimaryButton(
        context.tr('done'),
        icon: Icons.check_rounded,
        onPressed: () => Navigator.of(context).pop(),
      ),
    ];
  }
}
