import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'app_state.dart';
import 'auth.dart';
import 'common.dart';
import 'l10n.dart';
import 'theme.dart';

final _email = RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$');

String? _validateEmail(BuildContext context, String? v) {
  final s = v?.trim() ?? '';
  if (s.isEmpty) return context.tr('v_required');
  if (!_email.hasMatch(s)) return context.tr('v_email');
  return null;
}

/// App rule: 8+ characters with a letter and a number (Firebase itself only needs 6).
String? _validatePassword(BuildContext context, String? v) {
  final s = v ?? '';
  if (s.length < 8) return context.tr('v_password_len');
  if (!s.contains(RegExp('[A-Za-z]')) || !s.contains(RegExp('[0-9]'))) {
    return context.tr('v_password_mix');
  }
  return null;
}

/// Shared frame: brand mark, title, language switch.
class _AuthFrame extends StatelessWidget {
  const _AuthFrame({
    required this.title,
    required this.subtitle,
    required this.children,
    this.back = false,
  });
  final String title, subtitle;
  final List<Widget> children;
  final bool back;

  @override
  Widget build(BuildContext context) {
    final settings = context.settings;
    final arabic = settings.locale.languageCode == 'ar';
    return Scaffold(
      appBar: AppBar(
        automaticallyImplyLeading: back,
        actions: [
          TextButton.icon(
            onPressed: () => settings.locale = Locale(arabic ? 'en' : 'ar'),
            icon: const Icon(Icons.translate_rounded, size: 20),
            label: Text(arabic ? 'English' : 'العربية'),
          ),
          const SizedBox(width: Gap.sm),
        ],
      ),
      body: SafeArea(
        top: false,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(Gap.page, 0, Gap.page, Gap.xl),
          children: [
            PageHeader(
              title,
              subtitle: subtitle,
              leading: const BrandMark(size: 52),
            ),
            ...children,
          ],
        ),
      ),
    );
  }
}

/// A question with the button to the other form beside it, or under it when a word would not fit.
class _OtherForm extends StatelessWidget {
  const _OtherForm(this.question, this.action, {required this.onTap});
  final String question, action;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, box) {
      final style = context.text.bodyMedium;
      final button = TextButton(onPressed: onTap, child: Text(action));
      // the padding of the button is 12 at each side
      final taken =
          textRoom(context, action, context.text.labelLarge).line + 2 * Gap.md;
      return wordsFit(context, box.maxWidth - taken, [(question, style)])
          ? Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Flexible(child: Text(question, style: style)),
                button,
              ],
            )
          : Column(
              children: [
                Text(question, style: style, textAlign: TextAlign.center),
                button,
              ],
            );
    },
  );
}

class _PasswordField extends StatefulWidget {
  const _PasswordField({
    required this.controller,
    required this.label,
    this.validator,
    this.newPassword = false,
    this.onSubmitted,
  });
  final TextEditingController controller;
  final String label;
  final FormFieldValidator<String>? validator;
  final bool newPassword;
  final VoidCallback? onSubmitted;

  @override
  State<_PasswordField> createState() => _PasswordFieldState();
}

class _PasswordFieldState extends State<_PasswordField> {
  bool _hidden = true;

  @override
  Widget build(BuildContext context) => LabelledField(
    widget.label,
    suffix: true,
    builder: (label) => TextFormField(
      controller: widget.controller,
      obscureText: _hidden,
      autofillHints: [
        widget.newPassword ? AutofillHints.newPassword : AutofillHints.password,
      ],
      textInputAction: widget.onSubmitted == null
          ? TextInputAction.next
          : TextInputAction.done,
      onFieldSubmitted: (_) => widget.onSubmitted?.call(),
      validator: widget.validator,
      decoration: InputDecoration(
        labelText: label,
        prefixIcon: const Icon(Icons.lock_outline_rounded),
        suffixIcon: IconButton(
          tooltip: context.tr(_hidden ? 'show_password' : 'hide_password'),
          onPressed: () => setState(() => _hidden = !_hidden),
          icon: Icon(
            _hidden ? Icons.visibility_outlined : Icons.visibility_off_outlined,
          ),
        ),
      ),
    ),
  );
}

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key});

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _form = GlobalKey<FormState>();
  final _email = TextEditingController();
  final _password = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  /// Signs in with Firebase. On success the app's auth listener swaps this
  /// screen for the app.
  Future<void> _submit() async {
    if (_busy || !_form.currentState!.validate()) return;
    final auth = AppScope.read<AuthSession>(context);
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await auth.signIn(_email.text, _password.text);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = errorText(context, e);
        _busy = false;
      });
      return;
    }
    if (mounted) setState(() => _busy = false);
  }

  void _forgotPassword() => Navigator.of(context).push(
    MaterialPageRoute(
      builder: (_) => ForgotPasswordScreen(initialEmail: _email.text.trim()),
    ),
  );

  @override
  Widget build(BuildContext context) {
    final expired = context.auth.expired;
    return _AuthFrame(
      title: context.tr('login_title'),
      subtitle: context.tr('login_subtitle'),
      children: [
        if (expired) ...[
          ErrorBanner(context.tr('session_expired')),
          const SizedBox(height: Gap.lg),
        ],
        if (_error != null) ...[
          ErrorBanner(_error!),
          const SizedBox(height: Gap.lg),
        ],
        AppCard(
          child: Form(
            key: _form,
            child: AutofillGroup(
              child: Column(
                children: [
                  LabelledField(
                    context.tr('email'),
                    builder: (label) => TextFormField(
                      controller: _email,
                      keyboardType: TextInputType.emailAddress,
                      autofillHints: const [AutofillHints.email],
                      textInputAction: TextInputAction.next,
                      validator: (v) => _validateEmail(context, v),
                      decoration: InputDecoration(
                        labelText: label,
                        prefixIcon: const Icon(Icons.alternate_email_rounded),
                      ),
                    ),
                  ),
                  const SizedBox(height: Gap.md),
                  _PasswordField(
                    controller: _password,
                    label: context.tr('password'),
                    validator: (v) =>
                        (v ?? '').isEmpty ? context.tr('v_required') : null,
                    onSubmitted: _submit,
                  ),
                  Align(
                    alignment: AlignmentDirectional.centerEnd,
                    child: TextButton(
                      onPressed: _busy ? null : _forgotPassword,
                      child: Text(context.tr('forgot_password')),
                    ),
                  ),
                  const SizedBox(height: Gap.lg),
                  PrimaryButton(
                    context.tr('sign_in'),
                    icon: Icons.login_rounded,
                    onPressed: _busy ? null : _submit,
                  ),
                ],
              ),
            ),
          ),
        ),
        _OtherForm(
          context.tr('no_account'),
          context.tr('create_account'),
          onTap: () => Navigator.of(
            context,
          ).push(MaterialPageRoute(builder: (_) => const SignUpScreen())),
        ),
      ],
    );
  }
}

/// "Forgot password?": emails the patient a link to choose a new one. The answer is the same
/// for every address, so this form says nothing about who has an account.
class ForgotPasswordScreen extends StatefulWidget {
  const ForgotPasswordScreen({super.key, this.initialEmail = ''});

  /// What the patient had already typed on the sign-in screen.
  final String initialEmail;

  @override
  State<ForgotPasswordScreen> createState() => _ForgotPasswordScreenState();
}

class _ForgotPasswordScreenState extends State<ForgotPasswordScreen> {
  final _form = GlobalKey<FormState>();
  late final TextEditingController _email = TextEditingController(
    text: widget.initialEmail,
  );
  bool _busy = false, _sent = false;
  String? _error;

  @override
  void dispose() {
    _email.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_busy || !_form.currentState!.validate()) return;
    final auth = AppScope.read<AuthSession>(context);
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await auth.sendPasswordReset(_email.text);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = errorText(context, e);
        _busy = false;
      });
      return;
    }
    if (mounted) {
      setState(() {
        _busy = false;
        _sent = true;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return _AuthFrame(
      back: true,
      title: context.tr('forgot_title'),
      subtitle: context.tr('forgot_subtitle'),
      children: [
        if (_error != null) ...[
          ErrorBanner(_error!),
          const SizedBox(height: Gap.lg),
        ],
        if (_sent) ...[
          AppCard(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const IconCircle(Icons.mark_email_read_outlined, size: 40),
                const SizedBox(width: Gap.md),
                Expanded(
                  child: Text(
                    context.tr('forgot_sent', {'email': _email.text.trim()}),
                    style: context.text.bodyLarge,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: Gap.lg),
          PrimaryButton(
            context.tr('back_to_sign_in'),
            icon: Icons.login_rounded,
            onPressed: () => Navigator.of(context).pop(),
          ),
        ] else
          AppCard(
            child: Form(
              key: _form,
              child: Column(
                children: [
                  LabelledField(
                    context.tr('email'),
                    builder: (label) => TextFormField(
                      controller: _email,
                      keyboardType: TextInputType.emailAddress,
                      autofillHints: const [AutofillHints.email],
                      textInputAction: TextInputAction.done,
                      onFieldSubmitted: (_) => _submit(),
                      validator: (v) => _validateEmail(context, v),
                      decoration: InputDecoration(
                        labelText: label,
                        prefixIcon: const Icon(Icons.alternate_email_rounded),
                      ),
                    ),
                  ),
                  const SizedBox(height: Gap.xl),
                  PrimaryButton(
                    context.tr('send_reset_link'),
                    icon: Icons.mail_outline_rounded,
                    onPressed: _busy ? null : _submit,
                  ),
                ],
              ),
            ),
          ),
      ],
    );
  }
}

/// Profile › Change password: the current password, then the new one twice. The current one is
/// checked first (Firebase wants a recent sign-in), so a wrong one changes nothing.
class ChangePasswordScreen extends StatefulWidget {
  const ChangePasswordScreen({super.key});

  @override
  State<ChangePasswordScreen> createState() => _ChangePasswordScreenState();
}

class _ChangePasswordScreenState extends State<ChangePasswordScreen> {
  final _form = GlobalKey<FormState>();
  final _current = TextEditingController();
  final _next = TextEditingController();
  final _confirm = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    for (final c in [_current, _next, _confirm]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _submit() async {
    if (_busy || !_form.currentState!.validate()) return;
    final auth = AppScope.read<AuthSession>(context);
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await auth.changePassword(current: _current.text, next: _next.text);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = errorText(context, e);
        _busy = false;
      });
      return;
    }
    if (!mounted) return;
    showSnack(context, context.tr('password_changed'));
    Navigator.of(context).pop();
  }

  @override
  Widget build(BuildContext context) {
    return SubPage(
      title: context.tr('change_password'),
      children: [
        if (_error != null) ...[
          ErrorBanner(_error!),
          const SizedBox(height: Gap.lg),
        ],
        AppCard(
          child: Form(
            key: _form,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                _PasswordField(
                  controller: _current,
                  label: context.tr('current_password'),
                  validator: (v) =>
                      (v ?? '').isEmpty ? context.tr('v_required') : null,
                ),
                const SizedBox(height: Gap.md),
                _PasswordField(
                  controller: _next,
                  label: context.tr('new_password'),
                  newPassword: true,
                  validator: (v) =>
                      _validatePassword(context, v) ??
                      (v == _current.text
                          ? context.tr('v_password_same')
                          : null),
                ),
                Padding(
                  padding: const EdgeInsets.only(top: Gap.xs),
                  child: Text(
                    context.tr('password_rule'),
                    style: context.text.labelSmall,
                  ),
                ),
                const SizedBox(height: Gap.md),
                _PasswordField(
                  controller: _confirm,
                  label: context.tr('confirm_new_password'),
                  newPassword: true,
                  onSubmitted: _submit,
                  validator: (v) =>
                      v != _next.text ? context.tr('v_password_match') : null,
                ),
                const SizedBox(height: Gap.xl),
                PrimaryButton(
                  context.tr('update_password'),
                  icon: Icons.lock_reset_rounded,
                  onPressed: _busy ? null : _submit,
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

const _diabetesTypes = [
  'type1',
  'type2',
  'gestational',
  'prediabetes',
  'other',
];

class SignUpScreen extends StatefulWidget {
  const SignUpScreen({super.key});

  @override
  State<SignUpScreen> createState() => _SignUpScreenState();
}

class _SignUpScreenState extends State<SignUpScreen> {
  final _form = GlobalKey<FormState>();
  final _name = TextEditingController();
  final _email = TextEditingController();
  final _password = TextEditingController();
  final _confirm = TextEditingController();
  final _phone = TextEditingController();
  DateTime? _dob;
  String? _type;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    for (final c in [_name, _email, _password, _confirm, _phone]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _pickDob() async {
    final now = DateTime.now();
    final d = await showDatePicker(
      context: context,
      initialDate: _dob ?? DateTime(now.year - 30),
      firstDate: DateTime(1900),
      lastDate: now,
      initialEntryMode: DatePickerEntryMode.calendarOnly,
    );
    if (d != null) setState(() => _dob = d);
  }

  /// Creates the account with Firebase. On success the app's auth listener
  /// removes this page and opens the app.
  Future<void> _submit() async {
    if (_busy || !_form.currentState!.validate()) return;
    final auth = AppScope.read<AuthSession>(context);
    final phone = _phone.text.trim();
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await auth.signUp(
        email: _email.text,
        password: _password.text,
        fullName: _name.text,
        dateOfBirth: _dob,
        diabetesType: _type,
        phone: phone.isEmpty ? null : phone,
      );
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = errorText(context, e);
        _busy = false;
      });
      return;
    }
    if (mounted) setState(() => _busy = false);
  }

  @override
  Widget build(BuildContext context) {
    final loc = MaterialLocalizations.of(context);
    return _AuthFrame(
      back: true,
      title: context.tr('signup_title'),
      subtitle: context.tr('signup_subtitle'),
      children: [
        if (_error != null) ...[
          ErrorBanner(_error!),
          const SizedBox(height: Gap.lg),
        ],
        AppCard(
          child: Form(
            key: _form,
            child: AutofillGroup(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  LabelledField(
                    context.tr('full_name'),
                    builder: (label) => TextFormField(
                      controller: _name,
                      textCapitalization: TextCapitalization.words,
                      autofillHints: const [AutofillHints.name],
                      textInputAction: TextInputAction.next,
                      maxLength: 80,
                      validator: (v) => (v?.trim().length ?? 0) < 2
                          ? context.tr('v_name')
                          : null,
                      decoration: InputDecoration(
                        labelText: label,
                        prefixIcon: const Icon(Icons.person_outline_rounded),
                        counterText: '',
                      ),
                    ),
                  ),
                  const SizedBox(height: Gap.md),
                  LabelledField(
                    context.tr('email'),
                    builder: (label) => TextFormField(
                      controller: _email,
                      keyboardType: TextInputType.emailAddress,
                      autofillHints: const [AutofillHints.email],
                      textInputAction: TextInputAction.next,
                      validator: (v) => _validateEmail(context, v),
                      decoration: InputDecoration(
                        labelText: label,
                        prefixIcon: const Icon(Icons.alternate_email_rounded),
                      ),
                    ),
                  ),
                  const SizedBox(height: Gap.md),
                  _PasswordField(
                    controller: _password,
                    label: context.tr('password'),
                    newPassword: true,
                    validator: (v) => _validatePassword(context, v),
                  ),
                  Padding(
                    padding: const EdgeInsetsDirectional.only(
                      start: Gap.md,
                      top: Gap.xs,
                    ),
                    child: Text(
                      context.tr('password_rule'),
                      style: context.text.labelSmall,
                    ),
                  ),
                  const SizedBox(height: Gap.md),
                  _PasswordField(
                    controller: _confirm,
                    label: context.tr('confirm_password'),
                    newPassword: true,
                    validator: (v) => v != _password.text
                        ? context.tr('v_password_match')
                        : null,
                  ),
                  const SizedBox(height: Gap.xl),
                  Text(
                    context.tr('optional_details'),
                    style: context.text.labelMedium,
                  ),
                  const SizedBox(height: Gap.sm),
                  LabelledDropdown(
                    context.tr('diabetes_type'),
                    icon: Icons.bloodtype_outlined,
                    value: _type,
                    items: [
                      for (final t in _diabetesTypes) (t, context.tr('dt_$t')),
                    ],
                    onChanged: (v) => setState(() => _type = v),
                  ),
                  const SizedBox(height: Gap.md),
                  LabelledField(
                    context.tr('date_of_birth'),
                    builder: (label) => InkWell(
                      borderRadius: BorderRadius.circular(Radii.md),
                      onTap: _pickDob,
                      child: InputDecorator(
                        decoration: InputDecoration(
                          labelText: label,
                          prefixIcon: const Icon(Icons.cake_outlined),
                        ),
                        child: Text(
                          _dob == null
                              ? context.tr('not_set')
                              : loc.formatMediumDate(_dob!),
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(height: Gap.md),
                  LabelledField(
                    context.tr('phone'),
                    builder: (label) => TextFormField(
                      controller: _phone,
                      keyboardType: TextInputType.phone,
                      autofillHints: const [AutofillHints.telephoneNumber],
                      inputFormatters: [
                        FilteringTextInputFormatter.allow(
                          RegExp(r'[0-9+ ()-]'),
                        ),
                      ],
                      maxLength: 20,
                      validator: (v) {
                        final s = v?.trim() ?? '';
                        return s.isNotEmpty &&
                                s.replaceAll(RegExp('[^0-9]'), '').length < 6
                            ? context.tr('v_phone')
                            : null;
                      },
                      decoration: InputDecoration(
                        labelText: label,
                        prefixIcon: const Icon(Icons.phone_outlined),
                        counterText: '',
                      ),
                    ),
                  ),
                  const SizedBox(height: Gap.xl),
                  PrimaryButton(
                    context.tr('create_account'),
                    icon: Icons.person_add_alt_1_rounded,
                    onPressed: _busy ? null : _submit,
                  ),
                ],
              ),
            ),
          ),
        ),
        _OtherForm(
          context.tr('have_account'),
          context.tr('sign_in'),
          onTap: () => Navigator.of(context).pop(),
        ),
      ],
    );
  }
}
