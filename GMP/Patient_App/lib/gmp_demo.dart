// DEBUG-ONLY GMP engineering demo: open the EXISTING meal-plan screen for one of the SYNTHETIC demo patients of the
// local, isolated GMP demo backend (patient_interface/backend/demo/gmp_demo.py in the GMP Backend repository).
//
// Compiled in only when BOTH hold (compile-time constants, so release builds drop all of it):
//   * a debug build (kDebugMode), and
//   * flutter run --dart-define=GMP_DEMO=true
// Release builds always use the normal Firebase sign-in and the configured GMP Backend (GMP_BACKEND_URL).
//
// Backend address: --dart-define=GMP_DEMO_URL=http://host:port, otherwise
//   web / desktop     http://127.0.0.1:8200   (the demo server on this computer)
//   Android emulator  http://10.0.2.2:8200    (the emulator's alias for the host computer)
//   physical device   run `adb reverse tcp:8200 tcp:8200` (Android, USB) and pass GMP_DEMO_URL=http://127.0.0.1:8200;
//                     the demo server deliberately listens on localhost only.
// Demo patients and test targets are SYNTHETIC; the plans are engineering output, not medical advice.
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import 'common.dart';
import 'gmp_meal_plan.dart';
import 'gmp_meal_plan_screen.dart';
import 'theme.dart';
import 'time_zone_sync.dart';

/// True only in a debug build started with --dart-define=GMP_DEMO=true.
const bool kGmpDemoEnabled = kDebugMode && bool.fromEnvironment('GMP_DEMO');
const String _demoUrlOverride = String.fromEnvironment('GMP_DEMO_URL');

/// Where the debug demo looks for the local demo backend (see the header for platform differences).
String gmpDemoBaseUrl({bool web = kIsWeb, TargetPlatform? platform}) {
  if (_demoUrlOverride.isNotEmpty) return _demoUrlOverride;
  if (!web && (platform ?? defaultTargetPlatform) == TargetPlatform.android) return 'http://10.0.2.2:8200';
  return 'http://127.0.0.1:8200';
}

/// The SYNTHETIC patients of the demo backend (data/gmp_demo/patients.json in the ML repository).
class GmpDemoPatient {
  const GmpDemoPatient(this.uid, this.profile);
  final String uid;
  final String profile;

  /// The demo backend accepts this token for this demo patient only (no Firebase).
  String get token => 'demo-token-$uid';
}

const kGmpDemoPatients = [
  GmpDemoPatient('demo-a-standard', 'Standard test targets, no allergies (confirmed none), 1 snack'),
  GmpDemoPatient('demo-b-lower-carb', 'Lower-carbohydrate test targets'),
  GmpDemoPatient('demo-c-higher-energy', 'Higher-energy test targets'),
  GmpDemoPatient('demo-f-milk-allergy', 'Milk allergy - ingredient allergen data is unreviewed, so GMP refuses'),
];

/// Pick a synthetic demo patient, then the existing GMP screen shows what the real demo backend returns.
class GmpDemoScreen extends StatelessWidget {
  const GmpDemoScreen({super.key, this.baseUrl, this.clientFactory, this.timeZone = deviceTimeZone});

  final String? baseUrl;

  /// The patient's IANA time zone (the device's; tests inject a fixed one).
  final DeviceTimeZone timeZone;

  /// Tests inject the HTTP client; the app uses the default one.
  final GmpMealPlanService Function(GmpDemoPatient patient, String baseUrl)? clientFactory;

  @override
  Widget build(BuildContext context) {
    final url = baseUrl ?? gmpDemoBaseUrl();
    return Scaffold(
      appBar: AppBar(title: const Text('GMP demo (debug only)')),
      body: ListView(
        padding: const EdgeInsets.all(Gap.page),
        children: [
          AppCard(
            child: Text(
              'Isolated engineering demo. Synthetic patients and test targets; real USDA ingredient records. '
              'Not medical advice. Backend: $url',
              key: const Key('gmp_demo_notice'),
            ),
          ),
          const SizedBox(height: Gap.md),
          for (final p in kGmpDemoPatients)
            Padding(
              padding: const EdgeInsets.only(bottom: Gap.sm),
              child: AppCard(
                child: ListTile(
                  key: Key('gmp_demo_${p.uid}'),
                  contentPadding: EdgeInsets.zero,
                  title: Text(p.uid),
                  subtitle: Text(p.profile),
                  trailing: const Icon(Icons.chevron_right_rounded),
                  onTap: () => Navigator.of(context).push(MaterialPageRoute(
                    builder: (_) => GmpMealPlanScreen(
                      service: clientFactory?.call(p, url) ??
                          GmpMealPlanService(idToken: () async => p.token, baseUrl: url),
                      banner: Text('Demo patient: ${p.uid} - ${p.profile}', key: const Key('gmp_demo_banner')),
                      timeZone: timeZone,
                    ),
                  )),
                ),
              ),
            ),
        ],
      ),
    );
  }
}
