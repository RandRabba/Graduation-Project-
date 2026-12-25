import 'package:flutter/material.dart';
import 'notifications_screen.dart';
import 'app_state.dart';
import 'auth.dart';
import 'auth_screen.dart' show ChangePasswordScreen;
import 'caregiver_screen.dart';
import 'common.dart';
import 'doctor_chat_screen.dart';
import 'doctor_link_screen.dart';
import 'email_change.dart' show kEmailPattern;
import 'glucose_history_screen.dart';
import 'health_reports_screen.dart';
import 'l10n.dart';
import 'models.dart';
import 'my_medications_screen.dart';
import 'reminders_screen.dart';
import 'scale_screen.dart';
import 'sensor_screen.dart' show sensorStatus;
import 'theme.dart';
import 'weight.dart' show kScaleName;
import 'weight_history_screen.dart';

const _languages = [(Locale('en'), 'English'), (Locale('ar'), 'العربية')];
const _themes = [
  (ThemeMode.system, 'theme_system'),
  (ThemeMode.light, 'theme_light'),
  (ThemeMode.dark, 'theme_dark'),
];

class ProfileScreen extends StatelessWidget {
  const ProfileScreen({super.key, required this.onNavigate});

  /// Switches the bottom-nav tab (0 Sensor, 1 Summary, ...).
  final ValueChanged<int> onNavigate;

  @override
  Widget build(BuildContext context) {
    final settings = context.settings;
    final sensor = context.sensor;
    final unread = context.inbox.unread;
    void soon() => showSnack(context, context.tr('not_available'));
    final language = _languages
        .firstWhere(
          (l) => l.$1 == settings.locale,
          orElse: () => _languages.first,
        )
        .$2;
    final theme = _themes.firstWhere((t) => t.$1 == settings.themeMode).$2;
    return SafeArea(
      child: ListView(
        padding: const EdgeInsets.fromLTRB(Gap.page, Gap.md, Gap.page, Gap.xl),
        children: [
          PageHeader(context.tr('tab_profile')),
          const _ProfileHeader(),
          SettingsGroup(context.tr('group_health'), [
            SettingsTile(
              Icons.badge_outlined,
              context.tr('personal_info'),
              onTap: () => _open(context, const _PersonalInfoPage()),
            ),
            SettingsTile(
              Icons.monitor_heart_outlined,
              context.tr('target_range'),
              value: '$kTargetLow–$kTargetHigh mg/dL',
            ),
            SettingsTile(
              Icons.water_drop_outlined,
              context.tr('all_readings'),
              onTap: () => _open(context, const GlucoseHistoryScreen()),
            ),
            SettingsTile(
              Icons.monitor_weight_outlined,
              context.tr('weight_history'),
              onTap: () => _open(context, const WeightHistoryScreen()),
            ),
            SettingsTile(
              Icons.description_outlined,
              context.tr('reports_title'),
              onTap: () => _open(context, const HealthReportsScreen()),
            ),
            SettingsTile(
              Icons.notifications_none_rounded,
              context.tr('alerts_title'),
              value: unread > 0 ? context.tr('n_new', {'n': unread}) : null,
              onTap: () => _open(context, const NotificationsScreen()),
            ),
            SettingsTile(
              Icons.alarm_rounded,
              context.tr('reminders_title'),
              onTap: () => _open(context, const RemindersScreen()),
            ),
          ]),
          const SizedBox(height: Gap.sm),
          SettingsGroup(context.tr('group_account'), [
            SettingsTile(
              Icons.lock_outline_rounded,
              context.tr('change_password'),
              onTap: () => _open(context, const ChangePasswordScreen()),
            ),
          ]),
          const SizedBox(height: Gap.sm),
          SettingsGroup(context.tr('group_care'), [
            SettingsTile(
              Icons.link_rounded,
              context.tr('link_doctor_title'),
              onTap: () => _open(context, const DoctorLinkScreen()),
            ),
            SettingsTile(
              Icons.medical_services_outlined,
              context.tr('chat_doctor'),
              onTap: () => _open(context, const DoctorChatScreen()),
            ),
            SettingsTile(
              Icons.medication_outlined,
              context.tr('meds_title'),
              onTap: () => _open(context, const MyMedicationsScreen()),
            ),
            SettingsTile(
              Icons.family_restroom_rounded,
              context.tr('caregiver_title'),
              onTap: () => _open(context, const CaregiverScreen()),
            ),
          ]),
          const SizedBox(height: Gap.sm),
          SettingsGroup(context.tr('group_devices'), [
            SettingsTile(
              Icons.sensors_rounded,
              kSensorName,
              value: context.tr(sensorStatus(sensor, context.palette).$1),
              onTap: () => onNavigate(0),
            ),
            SettingsTile(
              Icons.monitor_weight_rounded,
              kScaleName,
              onTap: () => _open(context, const ScaleScreen()),
            ),
          ]),
          const SizedBox(height: Gap.sm),
          SettingsGroup(context.tr('group_prefs'), [
            SettingsTile(
              Icons.translate_rounded,
              context.tr('language'),
              value: language,
              onTap: () => _pick<Locale>(
                context,
                context.tr('language'),
                _languages,
                settings.locale,
                (l) => settings.locale = l,
              ),
            ),
            SettingsTile(
              Icons.dark_mode_outlined,
              context.tr('appearance'),
              value: context.tr(theme),
              onTap: () => _pick<ThemeMode>(
                context,
                context.tr('appearance'),
                [for (final (m, key) in _themes) (m, context.tr(key))],
                settings.themeMode,
                (m) => settings.themeMode = m,
              ),
            ),
          ]),
          const SizedBox(height: Gap.sm),
          SettingsGroup(context.tr('group_about'), [
            SettingsTile(
              Icons.info_outline_rounded,
              context.tr('about_app'),
              onTap: () => Navigator.of(
                context,
              ).push(MaterialPageRoute(builder: (_) => const _AboutPage())),
            ),
            SettingsTile(
              Icons.help_outline_rounded,
              context.tr('help'),
              soon: true,
              onTap: soon,
            ),
          ]),
          Center(
            child: TextButton.icon(
              onPressed: () => _signOut(context),
              style: TextButton.styleFrom(
                foregroundColor: context.palette.critical,
              ),
              icon: const Icon(Icons.logout_rounded),
              label: Text(context.tr('sign_out')),
            ),
          ),
          const SizedBox(height: Gap.sm),
          Center(
            child: Text(
              context.tr('version', {'v': kAppVersion}),
              style: context.text.labelSmall,
            ),
          ),
        ],
      ),
    );
  }

  static void _open(BuildContext context, Widget page) =>
      Navigator.of(context).push(MaterialPageRoute(builder: (_) => page));

  static Future<void> _signOut(BuildContext context) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(ctx.tr('sign_out_title')),
        content: Text(ctx.tr('sign_out_body'), style: ctx.text.bodyLarge),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: Text(ctx.tr('cancel')),
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            style: TextButton.styleFrom(foregroundColor: ctx.palette.critical),
            child: Text(ctx.tr('sign_out')),
          ),
        ],
      ),
    );
    if (ok == true && context.mounted) {
      await AppScope.read<AuthSession>(context).signOut();
    }
  }

  /// Bottom sheet with one tick-marked choice per option.
  static void _pick<T>(
    BuildContext context,
    String title,
    List<(T, String)> options,
    T current,
    ValueChanged<T> onPick,
  ) => showModalBottomSheet<void>(
    context: context,
    builder: (ctx) {
      final p = ctx.palette;
      return SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(Gap.lg, 0, Gap.lg, Gap.lg),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Padding(
                padding: const EdgeInsetsDirectional.only(
                  start: Gap.sm,
                  bottom: Gap.sm,
                ),
                child: Text(title, style: ctx.text.titleLarge),
              ),
              for (final (value, label) in options)
                ListTile(
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(Radii.md),
                  ),
                  selected: value == current,
                  selectedTileColor: p.primarySoft,
                  selectedColor: p.primary,
                  title: Text(
                    label,
                    style: const TextStyle(
                      fontSize: 16,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                  trailing: value == current
                      ? const Icon(Icons.check_circle_rounded)
                      : null,
                  onTap: () {
                    onPick(value);
                    Navigator.pop(ctx);
                  },
                ),
            ],
          ),
        ),
      );
    },
  );
}

/// Account header for the signed-in patient.
class _ProfileHeader extends StatelessWidget {
  const _ProfileHeader();

  @override
  Widget build(BuildContext context) {
    final user = context.auth.user;
    final name = (user?.fullName.isNotEmpty ?? false)
        ? user!.fullName
        : context.tr('guest');
    final signedIn = user?.email.isNotEmpty ?? false;
    final email = signedIn ? user!.email : context.tr('not_signed_in');
    const nameStyle = TextStyle(
      color: Colors.white,
      fontSize: 21,
      fontWeight: FontWeight.w700,
    );
    const emailStyle = TextStyle(color: Color(0xD9FFFFFF), fontSize: 14);
    final icon = Container(
      width: 64,
      height: 64,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        color: Colors.white.withAlpha(36),
      ),
      child: const Icon(Icons.person_rounded, size: 34, color: Colors.white),
    );
    return AppCard(
      gradient: context.palette.hero,
      margin: const EdgeInsets.only(bottom: Gap.xl),
      child: LayoutBuilder(
        builder: (context, box) {
          final room = box.maxWidth - 64 - Gap.lg;
          // an address may wrap after its "@"
          final at = email.indexOf('@') + 1;
          final parts = signedIn && at > 0
              ? [email.substring(0, at), email.substring(at)]
              : [email];
          bool fits(double width) => wordsFit(context, width, [
            for (final s in parts) (s, emailStyle),
          ]);
          final beside =
              wordsFit(context, room, [(name, nameStyle)]) && fits(room);
          var shown = parts.join('\u200b');
          // a part that is still too long may also wrap after a dot
          if (signedIn && !beside && !fits(box.maxWidth)) {
            shown = shown.replaceAll('.', '.\u200b');
          }
          final texts = Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(name, style: nameStyle),
              const SizedBox(height: 2),
              GluedText(email, drawn: shown, style: emailStyle),
            ],
          );
          return beside
              ? Row(
                  children: [
                    icon,
                    const SizedBox(width: Gap.lg),
                    Expanded(child: texts),
                  ],
                )
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    icon,
                    const SizedBox(height: Gap.md),
                    texts,
                  ],
                );
        },
      ),
    );
  }
}

/// Editable personal details. UI only for now: kept in memory until the backend is connected.
class _PersonalInfoPage extends StatefulWidget {
  const _PersonalInfoPage();

  @override
  State<_PersonalInfoPage> createState() => _PersonalInfoPageState();
}

class _PersonalInfoPageState extends State<_PersonalInfoPage> {
  static const _types = [
    'type1',
    'type2',
    'gestational',
    'prediabetes',
    'other',
  ];

  late final AppUser? _user = AppScope.read<AuthSession>(context).user;
  late final _name = TextEditingController(text: _user?.fullName);
  late final _email = TextEditingController(text: _user?.email);
  late final _phone = TextEditingController(text: _user?.phone);
  late DateTime? _dob = _user?.dateOfBirth;
  late String? _type = _user?.diabetesType;

  @override
  void dispose() {
    _name.dispose();
    _email.dispose();
    _phone.dispose();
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

  // Taps while the email is being changed are ignored (the button looks the same).
  bool _saving = false;

  /// Saves the details. A new email is changed first, through the backend; if that is
  /// refused the old email stays, the error is shown and the page stays open, but the
  /// other details are still saved.
  Future<void> _save() async {
    if (_saving) return;
    final auth = AppScope.read<AuthSession>(context);
    final oldEmail = _user?.email ?? '';
    final newEmail = _email.text.trim().toLowerCase();
    String? emailError;
    if (newEmail != oldEmail.toLowerCase()) {
      if (!kEmailPattern.hasMatch(newEmail)) {
        emailError = context.tr('v_email');
      } else {
        _saving = true;
        try {
          await auth.changeEmail(newEmail);
        } catch (e) {
          if (mounted) emailError = errorText(context, e);
        } finally {
          _saving = false;
        }
        if (!mounted) return;
      }
    }

    final phone = _phone.text.trim();
    auth.updateUser(
      AppUser(
        id: _user?.id ?? 'local',
        role: 'patient',
        email:
            auth.user?.email ?? oldEmail, // the new one only once it is changed
        fullName: _name.text.trim(),
        dateOfBirth: _dob,
        diabetesType: _type,
        phone: phone.isEmpty ? null : phone,
        doctorId: _user?.doctorId,
      ),
    );
    if (emailError != null) {
      showSnack(context, emailError);
      return;
    }
    showSnack(context, context.tr('info_saved'));
    Navigator.pop(context);
  }

  @override
  Widget build(BuildContext context) {
    final loc = MaterialLocalizations.of(context);
    return SubPage(
      title: context.tr('personal_info'),
      children: [
        AppCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              LabelledField(
                context.tr('full_name'),
                builder: (label) => TextField(
                  controller: _name,
                  textCapitalization: TextCapitalization.words,
                  decoration: InputDecoration(
                    labelText: label,
                    prefixIcon: const Icon(Icons.person_outline_rounded),
                  ),
                ),
              ),
              const SizedBox(height: Gap.md),
              LabelledField(
                context.tr('email'),
                builder: (label) => TextField(
                  controller: _email,
                  keyboardType: TextInputType.emailAddress,
                  decoration: InputDecoration(
                    labelText: label,
                    prefixIcon: const Icon(Icons.alternate_email_rounded),
                  ),
                ),
              ),
              const SizedBox(height: Gap.md),
              LabelledField(
                context.tr('phone'),
                builder: (label) => TextField(
                  controller: _phone,
                  keyboardType: TextInputType.phone,
                  decoration: InputDecoration(
                    labelText: label,
                    prefixIcon: const Icon(Icons.phone_outlined),
                  ),
                ),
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
              LabelledDropdown(
                context.tr('diabetes_type'),
                icon: Icons.bloodtype_outlined,
                value: _type,
                items: [for (final t in _types) (t, context.tr('dt_$t'))],
                onChanged: (v) => setState(() => _type = v),
              ),
            ],
          ),
        ),
        PrimaryButton(
          context.tr('save'),
          icon: Icons.check_rounded,
          onPressed: _save,
        ),
      ],
    );
  }
}

class _AboutPage extends StatelessWidget {
  const _AboutPage();

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Scaffold(
      appBar: pageBar(context, context.tr('about_app')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(
            Gap.page,
            Gap.sm,
            Gap.page,
            Gap.xl,
          ),
          children: [
            AppCard(
              child: Column(
                children: [
                  Container(
                    width: 76,
                    height: 76,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      gradient: p.hero,
                    ),
                    child: const Icon(
                      Icons.water_drop_rounded,
                      size: 36,
                      color: Colors.white,
                    ),
                  ),
                  const SizedBox(height: Gap.md),
                  Text(kAppName, style: context.text.headlineMedium),
                  Text(
                    context.tr('version', {'v': kAppVersion}),
                    style: context.text.bodyMedium,
                  ),
                  const SizedBox(height: Gap.lg),
                  Text(
                    context.tr('about_body'),
                    style: context.text.bodyLarge,
                    textAlign: TextAlign.center,
                  ),
                ],
              ),
            ),
            AppCard(
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  IconCircle(
                    Icons.health_and_safety_outlined,
                    color: p.caution,
                    size: 42,
                  ),
                  const SizedBox(width: Gap.md + 2),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          context.tr('medical_notice'),
                          style: context.text.titleMedium,
                        ),
                        const SizedBox(height: Gap.xs),
                        Text(
                          context.tr('about_disclaimer'),
                          style: context.text.bodyMedium,
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
