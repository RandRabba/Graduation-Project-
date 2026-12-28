// OPT-IN end-to-end: the patient-information client and screen against a LOCAL System Backend over real HTTP.
// Skipped unless PI_E2E_URL is set, e.g. PI_E2E_URL=http://127.0.0.1:8010/api/v1 flutter test test/gmp_patient_info_e2e_test.dart
//
// The backend must be a local test instance with the backend's test token verifier ("patient-token" = patient p1,
// "doctor-token" = doctor doc1) and SYNTHETIC data: p1 reported "Type 1", the linked doctor's consultation says
// "Type 2", nothing else recorded. Never point this at a real deployment.
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/gmp_patient_info.dart';
import 'package:patient_interface/gmp_patient_info_screen.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/theme.dart';

final String? base = Platform.environment['PI_E2E_URL'];

PatientInfoService svc(String token) =>
    PatientInfoService(idToken: () async => token, client: http.Client(), baseUrl: base);

Future<String> failure(Future<void> Function() action) async {
  try {
    await action();
  } on AppException catch (e) {
    return e.key;
  }
  return 'no error';
}

void main() {
  if (base == null) {
    test('patient information end-to-end (set PI_E2E_URL to run)', () {}, skip: 'PI_E2E_URL is not set');
    return;
  }
  setUpAll(() => HttpOverrides.global = null); // the real network, to the LOCAL backend only

  test('save every category through the real backend and read back its statuses', () async {
    final s = svc('patient-token');
    var info = await s.load();
    expect(info.allergies, isNull); // never answered = missing, not "none"
    expect(info.gmpField('allergies').status, 'not_collected');
    expect(info.diabetesType.field.source, 'conflict_patient_vs_doctor');
    expect(info.diabetesType.patientReported, 'Type 1');
    expect(info.diabetesType.doctorConfirmed, 'Type 2');

    await s.saveAllergies(confirmedNone: true);
    await s.saveRestrictions(
      confirmedNone: false,
      restrictions: [(code: 'vegetarian', kind: 'medical', details: 'SYNTHETIC')],
    );
    await s.saveSex('declined');
    await s.addMeasurement(kind: 'height', value: 172.5, measuredOn: DateTime(2026, 12, 1));
    await s.addMeasurement(kind: 'weight', value: 80, measuredOn: DateTime(2026, 12, 2));

    info = await s.load();
    expect(info.allergies!.confirmedNone, isTrue);
    expect(info.allergies!.reviewStatus, 'patient_reported'); // never approved automatically
    expect(info.allergies!.suppliedByRole, 'patient');
    expect(info.allergies!.suppliedAt, isNotNull);
    expect(info.gmpField('allergies').status, 'unknown');
    expect(info.gmpField('allergies').source, 'patient_reported_unreviewed');
    expect(info.restrictions!.list('restrictions').single, {'code': 'vegetarian', 'kind': 'medical', 'details': 'SYNTHETIC'});
    expect(info.gmpField('sex').source, 'declined');
    expect(info.latest('height')!.value, 172.5);
    expect(info.latest('height')!.unit, 'cm');
    expect(info.latest('height')!.measuredOn, DateTime(2026, 12, 1));
    expect(info.latest('height')!.recordedByRole, 'patient');
    expect(info.gmpField('weight').status, 'provided');
    expect(info.targets, isNull); // nutrition targets: nothing set, nothing approved
  });

  test('the backend refuses invalid values, a non-patient account and a bad token', () async {
    final s = svc('patient-token');
    // bypassing the form's own checks: the backend refuses a future date and an out-of-range value
    expect(await failure(() => s.addMeasurement(kind: 'weight', value: 70, measuredOn: DateTime(2100, 1, 1))),
        'pi_err_invalid');
    expect(await failure(() => s.addMeasurement(kind: 'height', value: 900, measuredOn: DateTime(2026, 12, 1))),
        'pi_err_invalid');
    expect(await failure(() => svc('doctor-token').load()), 'pi_err_forbidden');
    expect(await failure(() => svc('not-a-token').load()), 'session_expired');
  });

  testWidgets('the screen shows what the real backend stored', (tester) async {
    tester.view.physicalSize = const Size(412, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(
      theme: buildTheme(Brightness.light),
      supportedLocales: L10n.supported,
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: GmpPatientInfoScreen(service: svc('patient-token')),
    ));
    for (var i = 0; i < 100 && find.byKey(const Key('pi_card_allergies')).evaluate().isEmpty; i++) {
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 100)));
      await tester.pump();
    }
    expect(find.text('No known allergies'), findsOneWidget);
    expect(find.text('Waiting for doctor review'), findsWidgets);
    expect(find.text('172.5 cm'), findsOneWidget);
    expect(find.text('Answers differ'), findsOneWidget);
    expect(find.text('Approved'), findsNothing);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(minutes: 1)); // let the client's request timers expire
  });
}
