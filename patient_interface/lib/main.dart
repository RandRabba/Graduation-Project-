import 'package:firebase_core/firebase_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'app_state.dart';
import 'auth.dart';
import 'auth_screen.dart';
import 'common.dart';
import 'doctor_chat_screen.dart';
import 'firebase_options.dart';
import 'firestore_repositories.dart';
import 'l10n.dart';
import 'meals_screen.dart';
import 'models.dart';
import 'notifications.dart';
import 'profile_screen.dart';
import 'push.dart';
import 'push_firebase.dart';
import 'repositories.dart';
import 'sensor_screen.dart';
import 'simulator_inbox.dart';
import 'summary_screen.dart';
import 'theme.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await Firebase.initializeApp(options: DefaultFirebaseOptions.currentPlatform);
  runApp(const CgmApp());
}

class CgmApp extends StatefulWidget {
  const CgmApp({super.key, this.auth, this.scheduler, this.repos, this.push});

  /// Injected by tests. By default: Firebase sign in and device notifications.
  final AuthSession? auth;
  final ReminderScheduler? scheduler;

  /// Reminders, glucose, weight, alerts and doctor chat. By default: stored in Firestore
  /// (firebaseRepositories).
  final Repositories? repos;

  /// Push notifications from the doctor. By default: Firebase Cloud Messaging on Android with the default
  /// repositories, none otherwise (Chrome, tests).
  final PushNotifications? push;

  @override
  State<CgmApp> createState() => _CgmAppState();
}

class _CgmAppState extends State<CgmApp> with WidgetsBindingObserver {
  static final _light = buildTheme(Brightness.light);
  static final _dark = buildTheme(Brightness.dark);

  final _settings = AppSettings();
  final _sensor = SensorSession();
  final _trend = GlucoseTrendData();
  final _weights = WeightData();
  final _meals = MealLog();
  final _caregiver = CaregiverAssignment();
  final _nav = GlobalKey<NavigatorState>();
  final _messenger = GlobalKey<ScaffoldMessengerState>();
  late final _auth = widget.auth ?? AuthSession();
  late final _repos = widget.repos ?? firebaseRepositories();
  late final _inbox = AlertInbox(_repos.alerts);
  late final _reminders = ReminderList(
    _repos.reminders,
    widget.scheduler ??
        (LocalReminderScheduler.supported
            ? LocalReminderScheduler()
            : NoopReminderScheduler()),
  );
  late final _push =
      widget.push ??
      (pushSupported && widget.repos == null ? _firebasePush() : null);
  /// Alerts for readings made by the sensor simulator (test accounts only).
  /// None with injected repositories (tests).
  late final _simulator = widget.repos == null ? _simulatorInbox() : null;

  AuthStatus? _status;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _auth.addListener(_onAuth);
    // at sign-out, while the ID token is valid: this device stops getting the patient's notifications
    _auth.beforeSignOut = () async {
      await _push?.signingOut();
    };
    _auth.restore();
  }

  String _tr(String key, String fallback) {
    final c = _nav.currentContext;
    return c == null ? fallback : L10n.of(c, key);
  }

  PushNotifications _firebasePush() => PushNotifications(
    messaging: FirebasePushMessaging(),
    registry: DeviceRegistry(idToken: _auth.idToken),
    lang: () => _settings.locale.languageCode,
    chatOnScreen: () => doctorChatOnScreen.value,
    openChat: _openDoctorChat,
    showNotice: _showDoctorNotice,
    createChannel: () => createDoctorChannel(
      _tr('push_channel', 'Messages from your doctor'),
      _tr('push_channel_desc', 'Tells you when your doctor writes to you.'),
    ),
  );

  SimulatorInbox _simulatorInbox() {
    final glucose = FirestoreGlucoseRepository();
    return SimulatorInbox(
      isTestAccount: glucose.isTestAccount,
      readings: glucose.watchNewest,
      raiseAlert: glucose.alertForStored,
      onNew: _onSimulated,
    );
  }

  /// Simulator readings arrived: show them like readings the patient saved, and
  /// say that they are simulated.
  void _onSimulated(
    List<GlucoseReading> readings,
    List<AlertItem> alerts,
    bool live,
  ) {
    if (!mounted) return;
    _sensor.loadToday(_repos.glucose).catchError((_) {});
    _trend.addAll(readings);
    _inbox.refresh();
    if (!live && alerts.isEmpty) return;
    final label = _tr('simulator_new_reading', 'Simulator reading');
    _messenger.currentState?.showSnackBar(
      SnackBar(
        content: GluedText('$label: ${readings.first.value.round()} mg/dL'),
      ),
    );
  }

  /// A tapped notification: the chat with the doctor, on top of the signed-in patient's home (after the first frame,
  /// so it also works when the tap started the app).
  void _openDoctorChat() => WidgetsBinding.instance.addPostFrameCallback((_) {
    if (_auth.status != AuthStatus.signedIn || doctorChatOnScreen.value) return;
    _nav.currentState?.push(
      MaterialPageRoute<void>(builder: (_) => const DoctorChatScreen()),
    );
  });

  /// The doctor wrote while the app is open on another screen.
  void _showDoctorNotice() => _messenger.currentState?.showSnackBar(
    SnackBar(
      content: Text(_tr('push_new_message', 'New message from your doctor')),
      action: SnackBarAction(
        label: _tr('push_open', 'Open'),
        onPressed: _openDoctorChat,
      ),
    ),
  );

  /// Back in the app: read the reminders again (another device, or a reminder that ended
  /// while away) and make the device's schedule match them, and update the notifications
  /// badge (e.g. a health report made while the app was in the background).
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed &&
        _auth.status == AuthStatus.signedIn) {
      _reminders.load().catchError((_) {});
      _inbox.refresh();
    }
  }

  /// Loads the patient's data on sign-in and wipes it on sign-out.
  void _onAuth() {
    if (_auth.status == _status) return;
    _status = _auth.status;
    // drop pushed pages (sign-up, or screens left open when a session expired)
    _nav.currentState?.popUntil((r) => r.isFirst);
    switch (_status!) {
      case AuthStatus.signedIn:
        _caregiver.bind(_auth.user!.id);
        _sensor.loadToday(_repos.glucose).catchError((_) {});
        _trend.load(_repos.glucose);
        _weights.load(_repos.weights);
        _inbox.refresh();
        _reminders.load().catchError((_) {});
        _push?.signedIn();
        _simulator?.start();
      case AuthStatus.signedOut:
        _simulator?.stop();
        _sensor.remove();
        _trend.clear();
        _weights.clear();
        _meals.clear();
        _caregiver.unbind();
        _inbox.unread = 0;
        _reminders.clear();
      case AuthStatus.unknown:
        break;
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _auth.removeListener(_onAuth);
    _simulator?.stop();
    for (final n in [
      _settings,
      _sensor,
      _trend,
      _weights,
      _meals,
      _caregiver,
      _auth,
      _inbox,
      _reminders,
    ]) {
      n.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => RepositoryScope(
    repos: _repos,
    child: AppScope<AppSettings>(
      notifier: _settings,
      child: AppScope<SensorSession>(
        notifier: _sensor,
        child: AppScope<GlucoseTrendData>(
          notifier: _trend,
          child: AppScope<WeightData>(
            notifier: _weights,
            child: AppScope<MealLog>(
              notifier: _meals,
              child: AppScope<AuthSession>(
                notifier: _auth,
                child: AppScope<AlertInbox>(
                  notifier: _inbox,
                  child: AppScope<ReminderList>(
                    notifier: _reminders,
                    child: AppScope<CaregiverAssignment>(
                      notifier: _caregiver,
                      child: ListenableBuilder(
                        listenable: _settings,
                        builder: (context, _) => MaterialApp(
                          navigatorKey: _nav,
                          scaffoldMessengerKey: _messenger,
                          debugShowCheckedModeBanner: false,
                          title: kAppName,
                          theme: _light,
                          darkTheme: _dark,
                          themeMode: _settings.themeMode,
                          locale: _settings.locale,
                          supportedLocales: L10n.supported,
                          localizationsDelegates:
                              GlobalMaterialLocalizations.delegates,
                          home: ListenableBuilder(
                            listenable: _auth,
                            builder: (context, _) => switch (_auth.status) {
                              AuthStatus.signedIn => const AppShell(),
                              AuthStatus.signedOut => const LoginScreen(),
                              AuthStatus.unknown => const _Splash(),
                            },
                          ),
                        ),
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    ),
  );
}

/// Shown while the saved session is checked, or when that check couldn't reach the server.
class _Splash extends StatelessWidget {
  const _Splash();

  @override
  Widget build(BuildContext context) {
    final auth = context.auth;
    final error = auth.restoreError;
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(Gap.page),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const BrandMark(size: 72),
                const SizedBox(height: Gap.xl),
                if (error == null)
                  const CircularProgressIndicator()
                else ...[
                  ErrorState(
                    message: errorText(context, error),
                    onRetry: auth.restore,
                  ),
                  TextButton(
                    onPressed: auth.signOut,
                    child: Text(context.tr('sign_out')),
                  ),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}

// (outlined icon, selected icon, label key, tour text key)
const _tabs = [
  (Icons.sensors_outlined, Icons.sensors_rounded, 'tab_sensor', 'tour_sensor'),
  (
    Icons.insights_outlined,
    Icons.insights_rounded,
    'tab_summary',
    'tour_summary',
  ),
  (
    Icons.restaurant_outlined,
    Icons.restaurant_rounded,
    'tab_meals',
    'tour_meals',
  ),
  (
    Icons.person_outline_rounded,
    Icons.person_rounded,
    'tab_profile',
    'tour_profile',
  ),
];

class AppShell extends StatefulWidget {
  const AppShell({super.key});

  @override
  State<AppShell> createState() => _AppShellState();
}

class _AppShellState extends State<AppShell> {
  int _index = 0;
  int _step = 0;

  /// The guided tour shows once, right after sign-up — not on every login.
  late bool _touring = AppScope.read<AuthSession>(context).showTour;

  void _endTour() => setState(() {
    _touring = false;
    AppScope.read<AuthSession>(context).showTour = false;
  });

  void _go(int i) => setState(() {
    _index = i;
    if (_touring) _step = i; // keep the tour in step with the tab bar
  });

  void _next() => setState(() {
    if (_step == _tabs.length - 1) {
      _endTour();
    } else {
      _step++;
      _index = _step; // the tour walks through the tabs
    }
  });

  @override
  Widget build(BuildContext context) {
    final dark = Theme.of(context).brightness == Brightness.dark;
    final pages = [
      SensorScreen(onNavigate: _go),
      SummaryScreen(onNavigate: _go),
      const MealsScreen(),
      ProfileScreen(onNavigate: _go),
    ];
    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: (dark ? SystemUiOverlayStyle.light : SystemUiOverlayStyle.dark)
          .copyWith(statusBarColor: Colors.transparent),
      child: Scaffold(
        body: Stack(
          fit: StackFit.expand,
          children: [
            IndexedStack(
              index: _index,
              sizing: StackFit.expand,
              children: [
                // pause animations on hidden tabs
                for (var i = 0; i < pages.length; i++)
                  TickerMode(enabled: i == _index, child: pages[i]),
              ],
            ),
            if (_touring)
              Positioned.fill(
                child: _Tour(step: _step, onNext: _next, onSkip: _endTour),
              ),
          ],
        ),
        bottomNavigationBar: _NavBar(index: _index, onTap: _go),
      ),
    );
  }
}

/// Floating rounded tab bar.
class _NavBar extends StatelessWidget {
  const _NavBar({required this.index, required this.onTap});
  final int index;
  final ValueChanged<int> onTap;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return SafeArea(
      top: false,
      minimum: const EdgeInsets.only(bottom: Gap.sm),
      child: Container(
        margin: const EdgeInsets.fromLTRB(Gap.md, Gap.xs, Gap.md, Gap.xs),
        padding: const EdgeInsets.symmetric(
          horizontal: Gap.xs,
          vertical: Gap.xs + 2,
        ),
        decoration: BoxDecoration(
          color: p.surface,
          borderRadius: BorderRadius.circular(Radii.xl),
          border: Border.all(color: p.border),
          boxShadow: [
            BoxShadow(
              color: p.shadow,
              blurRadius: 24,
              offset: const Offset(0, 8),
            ),
          ],
        ),
        child: Row(
          children: [
            for (var i = 0; i < _tabs.length; i++)
              Expanded(
                child: _NavItem(
                  key: ValueKey('nav-$i'),
                  tab: _tabs[i],
                  selected: i == index,
                  onTap: () => onTap(i),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _NavItem extends StatelessWidget {
  const _NavItem({
    super.key,
    required this.tab,
    required this.selected,
    required this.onTap,
  });
  final (IconData, IconData, String, String) tab;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final color = selected ? p.primary : p.muted;
    return Semantics(
      selected: selected,
      button: true,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(Radii.lg),
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: Gap.xs),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              AnimatedContainer(
                duration: const Duration(milliseconds: 220),
                width: 52,
                height: 32,
                alignment: Alignment.center,
                decoration: BoxDecoration(
                  color: selected ? p.primarySoft : Colors.transparent,
                  borderRadius: BorderRadius.circular(Radii.md),
                ),
                child: Icon(selected ? tab.$2 : tab.$1, size: 24, color: color),
              ),
              const SizedBox(height: Gap.xs),
              Text(
                context.tr(tab.$3),
                // four labels share the width of the phone, so they grow less than other text: up
                // to the limit Material's own navigation bar has
                textScaler: MediaQuery.textScalerOf(
                  context,
                ).clamp(maxScaleFactor: 1.3),
                style: TextStyle(
                  fontSize: 11.5,
                  fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
                  color: color,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// First-run tour: dimmed screen, one clear card with Skip / Next, and a pointer to the active tab.
class _Tour extends StatelessWidget {
  const _Tour({required this.step, required this.onNext, required this.onSkip});
  final int step;
  final VoidCallback onNext, onSkip;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final tab = _tabs[step];
    final last = step == _tabs.length - 1;
    // a little less room at the sides when the title would not fit
    final card = MediaQuery.sizeOf(context).width - 2 * Gap.lg;
    final title = (context.tr(tab.$3), context.text.headlineMedium);
    final side = wordsFit(context, card - 2 * (Gap.xl + 4), [title])
        ? Gap.xl + 4
        : Gap.lg;
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: () {}, // swallow taps while the tour is showing
      child: ColoredBox(
        color: const Color(0xB3061019),
        child: SafeArea(
          child: Column(
            mainAxisAlignment: MainAxisAlignment.end,
            children: [
              Container(
                width: double.infinity,
                margin: const EdgeInsets.symmetric(horizontal: Gap.lg),
                padding: EdgeInsets.symmetric(
                  horizontal: side,
                  vertical: Gap.xl + 4,
                ),
                decoration: BoxDecoration(
                  color: p.surface,
                  borderRadius: BorderRadius.circular(Radii.xl),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        IconCircle(tab.$2, size: 44),
                        const SizedBox(width: Gap.md),
                        Text(
                          context.tr('tour_step', {
                            'n': step + 1,
                            'total': _tabs.length,
                          }),
                          style: TextStyle(
                            fontSize: 13,
                            fontWeight: FontWeight.w700,
                            color: p.primary,
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: Gap.md),
                    Text(
                      context.tr(tab.$3),
                      style: context.text.headlineMedium,
                    ),
                    const SizedBox(height: Gap.sm),
                    Text(context.tr(tab.$4), style: context.text.bodyLarge),
                    const SizedBox(height: Gap.xl),
                    Row(
                      children: [
                        TextButton(
                          onPressed: onSkip,
                          style: TextButton.styleFrom(
                            foregroundColor: p.muted,
                            minimumSize: const Size(64, 52),
                          ),
                          child: Text(
                            context.tr('skip'),
                            style: const TextStyle(fontSize: 16),
                          ),
                        ),
                        const Spacer(),
                        FilledButton(
                          onPressed: onNext,
                          style: FilledButton.styleFrom(
                            backgroundColor: p.primary,
                            foregroundColor: p.onPrimary,
                            minimumSize: const Size(120, 52),
                            shape: const StadiumBorder(),
                          ),
                          child: Text(
                            context.tr(last ? 'done' : 'next'),
                            style: const TextStyle(
                              fontSize: 16,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
              // pointer aimed at the active tab (mirrors in RTL)
              Align(
                alignment: AlignmentDirectional(
                  -1 + (2 * step + 1) / _tabs.length,
                  0,
                ),
                child: const Icon(
                  Icons.arrow_drop_down,
                  size: 44,
                  color: Colors.white,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
