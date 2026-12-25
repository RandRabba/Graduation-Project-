import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app_state.dart';
import 'auth.dart';
import 'common.dart';
import 'doctor_connection.dart';
import 'doctor_link.dart';
import 'l10n.dart';
import 'repositories.dart';
import 'theme.dart';

/// Profile > Link with your doctor. The patient types the code the doctor made in the dashboard;
/// the backend then links the patient to that doctor.
///
/// A patient who is connected (their conversation has no `unlinkedAt`) sees that instead, with
/// "Unlink Doctor": after a confirmation the backend ends the link, and the code form is shown
/// again. When the connection cannot be read, the code form is shown (as before this check).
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

  /// Null while it is being read.
  DoctorConnection? _connection;
  bool _unlinking = false;

  DoctorLinkService get _svc =>
      _service ??= widget.service ??
          DoctorLinkService(idToken: AppScope.read<AuthSession>(context).idToken);

  DoctorConnectionApi get _connectionApi =>
      context
          .getInheritedWidgetOfExactType<RepositoryScope>()
          ?.repos
          .doctorConnection ??
      FirestoreDoctorConnection();

  @override
  void initState() {
    super.initState();
    _readConnection();
  }

  @override
  void dispose() {
    _code.dispose();
    _service?.close();
    super.dispose();
  }

  Future<void> _readConnection() async {
    final api = _connectionApi;
    if (_connection != null) setState(() => _connection = null);
    DoctorConnection connection;
    try {
      connection = await api.current();
    } catch (_) {
      connection = DoctorConnection.none; // cannot tell: the code form, as before
    }
    if (mounted) setState(() => _connection = connection);
  }

  Future<void> _confirmUnlink() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        icon: Icon(Icons.link_off_rounded, color: ctx.palette.critical),
        title: Text(ctx.tr('unlink_title')),
        content: Text(ctx.tr('unlink_body'), style: ctx.text.bodyLarge),
        actions: [
          TextButton(
            key: const ValueKey('unlink-cancel'),
            onPressed: () => Navigator.pop(ctx, false),
            child: Text(ctx.tr('cancel')),
          ),
          TextButton(
            key: const ValueKey('unlink-confirm'),
            onPressed: () => Navigator.pop(ctx, true),
            style: TextButton.styleFrom(foregroundColor: ctx.palette.critical),
            child: Text(ctx.tr('unlink_confirm')),
          ),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    setState(() => _unlinking = true);
    try {
      await _svc.unlink();
      if (!mounted) return;
      showSnack(context, context.tr('unlink_done'));
      await _readConnection();
    } catch (e) {
      if (mounted) showSnack(context, errorText(context, e));
    } finally {
      if (mounted) setState(() => _unlinking = false);
    }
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
    final connection = _connection;
    return SubPage(
      title: context.tr('link_doctor_title'),
      children: [
        if (done != null)
          ..._success(context, done)
        else if (connection == null)
          const LoadingState()
        else if (connection == DoctorConnection.linked)
          ..._connected(context)
        else
          ..._entry(context),
      ],
    );
  }

  List<Widget> _connected(BuildContext context) {
    final p = context.palette;
    return [
      AppCard(
        key: const ValueKey('doctor-connected'),
        child: Column(
          children: [
            IconCircle(Icons.verified_rounded, color: p.normal, size: 64),
            const SizedBox(height: Gap.lg),
            Text(
              context.tr('link_connected_title'),
              style: context.text.titleLarge,
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: Gap.sm),
            Text(
              context.tr('link_connected_body'),
              style: context.text.bodyMedium,
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: Gap.md),
            StatusPill(
              context.tr('link_connected_badge'),
              p.normal,
              icon: Icons.check_circle_rounded,
            ),
          ],
        ),
      ),
      Center(
        child: TextButton.icon(
          key: const ValueKey('unlink-doctor'),
          onPressed: _unlinking ? null : _confirmUnlink,
          style: TextButton.styleFrom(foregroundColor: p.critical),
          icon: const Icon(Icons.link_off_rounded),
          label: Text(context.tr(_unlinking ? 'unlinking' : 'unlink_button')),
        ),
      ),
    ];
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
      child: LabelledField(
        context.tr('link_code_label'),
        hint: context.tr('link_code_hint'),
        builder: (label) => TextFormField(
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
            labelText: label,
            hintText: label == null ? null : context.tr('link_code_hint'),
            // too long for one line: it wraps after a hyphen
            hint: label != null
                ? null
                : Text(
                    context.tr('link_code_hint'),
                    style: context.text.bodyLarge!.copyWith(color: context.palette.hint),
                  ),
            prefixIcon: const Icon(Icons.vpn_key_outlined),
          ),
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
