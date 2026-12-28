import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:patient_interface/gmp_patient_info.dart';
import 'package:patient_interface/gmp_patient_info_screen.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/theme.dart';

// SYNTHETIC records in the System Backend's JSON shape (backend/app/api/v1/patient_info.py,
// backend/app/services/patient_info.py). No real patient data.

Map<String, Object?> section(Map<String, Object?> data,
        {String role = 'patient', String review = 'patient_reported', String? reviewedAt}) =>
    {
      'data': data,
      'supplied_by_uid': 'p1',
      'supplied_by_role': role,
      'supplied_at': '2026-12-20T09:00:00Z',
      'review_status': review,
      'reviewed_by_uid': reviewedAt == null ? null : 'doc1',
      'reviewed_at': reviewedAt,
    };

Map<String, Object?> measurement(String kind, num value, String on, {String role = 'patient', String? at}) => {
      'id': 'm-$kind-$on-$value',
      'kind': kind,
      'value': value,
      'unit': kind == 'height' ? 'cm' : 'kg',
      'measured_on': on,
      'recorded_by_uid': role == 'patient' ? 'p1' : 'doc1',
      'recorded_by_role': role,
      'recorded_at': at ?? '${on}T10:00:00Z',
    };

Map<String, Object?> view({
  Map<String, Object?> allergies = const {'status': 'not_collected', 'source': null},
  Map<String, Object?> restrictions = const {'status': 'not_collected', 'source': null},
  Map<String, Object?> sex = const {'status': 'not_collected', 'source': null},
  Map<String, Object?> diabetes = const {'status': 'not_collected', 'source': null},
  String? reported,
  String? confirmed,
  Map<String, Object?> targets = const {'status': 'not_collected', 'source': null},
}) =>
    {
      'allergies': allergies,
      'dietary_restrictions': restrictions,
      'sex': sex,
      'height': {'status': 'not_collected', 'source': null},
      'weight': {'status': 'not_collected', 'source': null},
      'diabetes_type': {
        ...diabetes,
        'sources': {'patient_reported': reported, 'doctor_confirmed': confirmed, 'doctor_confirmed_consultation_at': null},
      },
      'nutrition_targets': targets,
    };

/// A tiny fake System Backend.
class FakeBackend {
  Map<String, Object?> sections = {'allergies': null, 'dietary_restrictions': null, 'sex': null};
  List<Map<String, Object?>> measurements = [];
  Map<String, Object?> gmp = view();
  Map<String, Object?>? current;
  final requests = <(String, String, Object?)>[];
  int? failLoad, failSave; // status code; 0 = no connection
  int loads = 0;

  http.Response json(int code, Object? body) =>
      http.Response.bytes(utf8.encode(jsonEncode(body)), code, headers: {'content-type': 'application/json'});

  MockClient get client => MockClient((req) async {
        expect(req.headers['Authorization'], 'Bearer patient-token');
        final path = req.url.path;
        final body = req.body.isEmpty ? null : jsonDecode(req.body);
        requests.add((req.method, path, body));
        if (req.method == 'GET') {
          if (failLoad != null) {
            final code = failLoad!;
            failLoad = null;
            if (code == 0) throw http.ClientException('no connection');
            return json(code, {'detail': 'refused'});
          }
          if (path == '/api/v1/me/patient-info') {
            loads++;
            return json(200, {'patient_uid': 'p1', 'sections': sections, 'measurements': measurements, 'gmp_view': gmp});
          }
          if (path == '/api/v1/me/nutrition-targets') return json(200, {'current': current});
        }
        if (failSave != null) {
          final code = failSave!;
          failSave = null;
          if (code == 0) throw http.ClientException('no connection');
          return json(code, {'detail': 'refused'});
        }
        if (req.method == 'PUT' && path == '/api/v1/me/patient-info/allergies') {
          sections['allergies'] = section(body as Map<String, Object?>);
          return json(200, sections['allergies']);
        }
        if (req.method == 'PUT' && path == '/api/v1/me/patient-info/dietary-restrictions') {
          sections['dietary_restrictions'] = section(body as Map<String, Object?>);
          return json(200, sections['dietary_restrictions']);
        }
        if (req.method == 'PUT' && path == '/api/v1/me/patient-info/sex') {
          sections['sex'] = section(body as Map<String, Object?>);
          return json(200, sections['sex']);
        }
        if (req.method == 'POST' && path == '/api/v1/me/patient-info/measurements') {
          final b = body as Map<String, Object?>;
          final m = measurement(b['kind'] as String, b['value'] as num, b['measured_on'] as String);
          measurements.add(m);
          return json(201, m);
        }
        return json(404, {'detail': 'Not Found'});
      });

  List<(String, String, Object?)> get writes => [for (final r in requests) if (r.$1 != 'GET') r];
}

PatientInfoService service(FakeBackend b) => PatientInfoService(
      idToken: () async => 'patient-token',
      client: b.client,
      baseUrl: 'http://sb.test/api/v1',
    );

Widget app(FakeBackend b, {Locale locale = const Locale('en')}) => MaterialApp(
      theme: buildTheme(Brightness.light),
      locale: locale,
      supportedLocales: L10n.supported,
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: GmpPatientInfoScreen(service: service(b), today: () => DateTime(2027, 1, 4)),
    );

Future<void> pumpScreen(WidgetTester tester, FakeBackend b, {Locale locale = const Locale('en')}) async {
  tester.view.physicalSize = const Size(412, 2400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(app(b, locale: locale));
  await tester.pumpAndSettle();
}

Future<void> scrollTo(WidgetTester tester, Finder f) async {
  await tester.scrollUntilVisible(f, 200, scrollable: find.byType(Scrollable).first);
  await tester.pumpAndSettle();
}

Future<void> tapKey(WidgetTester tester, String key) async {
  await scrollTo(tester, find.byKey(Key(key)));
  await tester.tap(find.byKey(Key(key)));
  await tester.pumpAndSettle();
}

Finder inCard(String card, String text) =>
    find.descendant(of: find.byKey(Key(card)), matching: find.textContaining(text));

void main() {
  group('contract with the System Backend', () {
    // The codes must be exactly the backend's (backend/app/schemas/patient_info.py, same repository).
    final schema = File('../backend/app/schemas/patient_info.py');

    List<String> literal(String name) {
      final m = RegExp('$name = Literal\\[([^\\]]*)\\]', multiLine: true).firstMatch(schema.readAsStringSync());
      expect(m, isNotNull, reason: name);
      return [for (final s in RegExp(r'"([a-z_]+)"').allMatches(m!.group(1)!)) s.group(1)!];
    }

    test('allergen and restriction codes, sex values, kinds and units match the backend schema', () {
      expect(schema.existsSync(), isTrue);
      expect(kAllergenCodes, literal('AllergenCode'));
      expect(kRestrictionCodes, literal('RestrictionCode'));
      final text = schema.readAsStringSync();
      expect(text, contains('value: Literal["female", "male", "declined"]'));
      expect(kSexValues, ['female', 'male', 'declined']);
      expect(text, contains('kind: Literal["preference", "medical"]'));
      expect(kRestrictionKinds, ['preference', 'medical']);
      expect(text, contains('MEASUREMENT_UNITS = {"height": "cm", "weight": "kg"}'));
      expect(kMeasurementUnits, {'height': 'cm', 'weight': 'kg'});
      expect(text, contains('value: float = Field(gt=0, le=500'));
      expect(kMeasurementMax, 500);
    });

    test('every new text exists in English and Arabic', () {
      final l10n = File('lib/l10n.dart').readAsStringSync();
      final keys = {for (final m in RegExp(r"'(pi_[a-z0-9_]+)':").allMatches(l10n)) m.group(1)!};
      expect(keys, isNotEmpty);
      for (final k in keys) {
        expect(RegExp("'$k':").allMatches(l10n).length, 2, reason: '$k must be in both tables');
      }
      for (final c in kAllergenCodes) {
        expect(keys, contains('pi_allergen_$c'));
      }
      for (final c in kRestrictionCodes) {
        expect(keys, contains('pi_restriction_$c'));
      }
    });

    test('typed measurements: backend range only, Arabic-Indic digits and decimal separators', () {
      expect(parseMeasurement('172.5'), 172.5);
      expect(parseMeasurement('١٧٢٫٥'), 172.5);
      expect(parseMeasurement('72,4'), 72.4);
      expect(parseMeasurement('500'), 500);
      for (final bad in ['', '0', '-3', '500.1', 'abc', '1e2', '12.']) {
        expect(parseMeasurement(bad), isNull, reason: bad);
      }
    });

    test('the service never sends an empty answer as "none"', () async {
      final b = FakeBackend();
      final s = service(b);
      await expectLater(s.saveAllergies(confirmedNone: false), throwsA(isA<Exception>()));
      await expectLater(
        s.saveAllergies(confirmedNone: true, allergens: [(code: 'eggs', details: '')]),
        throwsA(isA<Exception>()),
      );
      await expectLater(s.saveRestrictions(confirmedNone: false), throwsA(isA<Exception>()));
      expect(b.writes, isEmpty);
    });
  });

  group('GmpPatientInfoScreen', () {
    testWidgets('nothing answered: every section is shown as missing, nothing is defaulted', (tester) async {
      final b = FakeBackend();
      await pumpScreen(tester, b);
      expect(find.byKey(const Key('pi_intro')), findsOneWidget);
      for (final card in ['pi_card_allergies', 'pi_card_restrictions', 'pi_card_sex']) {
        expect(inCard(card, 'Not answered'), findsWidgets, reason: card);
      }
      await scrollTo(tester, find.byKey(const Key('pi_card_targets')));
      expect(inCard('pi_card_height', 'Not answered'), findsWidgets);
      expect(inCard('pi_card_weight', 'Not answered'), findsWidgets);
      expect(inCard('pi_card_diabetes_type', 'not recorded'), findsNWidgets(2));
      expect(inCard('pi_card_targets', 'hasn’t set nutrition targets'), findsOneWidget);
      expect(find.textContaining('Approved'), findsNothing);
      expect(find.textContaining('Reviewed'), findsNothing);
    });

    testWidgets('existing information with its provenance and the backend\'s review status', (tester) async {
      final b = FakeBackend()
        ..sections = {
          'allergies': section({
            'confirmed_none': false,
            'allergens': [
              {'code': 'peanuts', 'details': 'SYNTHETIC: hives'},
            ],
            'other_allergies': [],
          }),
          'dietary_restrictions': section({
            'confirmed_none': true,
            'restrictions': [],
            'other_restrictions': [],
          }, role: 'patient', review: 'clinician_reviewed', reviewedAt: '2026-12-21T09:00:00Z'),
          'sex': section({'value': 'declined'}),
        }
        ..measurements = [
          measurement('height', 170, '2026-12-01'),
          measurement('height', 171.5, '2026-12-15', role: 'clinician'),
          measurement('weight', 80, '2026-12-10'),
        ]
        ..gmp = view(
          allergies: {'status': 'unknown', 'source': 'patient_reported_unreviewed'},
          restrictions: {'status': 'provided', 'source': 'clinician_reviewed'},
          sex: {'status': 'unknown', 'source': 'declined'},
          targets: {'status': 'provided', 'source': 'clinician_entered'},
        )
        ..current = {'id': 't1', 'status': 'pending_approval', 'submitted_at': '2026-12-22T09:00:00Z'};
      await pumpScreen(tester, b);
      expect(inCard('pi_card_allergies', 'Peanuts — SYNTHETIC: hives'), findsOneWidget);
      expect(inCard('pi_card_allergies', 'Waiting for doctor review'), findsOneWidget);
      expect(inCard('pi_card_allergies', 'until your doctor reviews it'), findsOneWidget);
      expect(inCard('pi_card_allergies', 'Entered by you on'), findsOneWidget);
      expect(inCard('pi_card_restrictions', 'No dietary restrictions'), findsOneWidget);
      expect(inCard('pi_card_restrictions', 'Reviewed by your doctor'), findsOneWidget);
      expect(inCard('pi_card_restrictions', 'reviewed by your doctor on'), findsOneWidget);
      expect(inCard('pi_card_sex', 'Prefer not to say'), findsOneWidget);
      expect(inCard('pi_card_sex', 'chose not to say'), findsOneWidget);
      await scrollTo(tester, find.byKey(const Key('pi_card_targets')));
      // the newest measured_on is used, with its own date and recorder
      expect(inCard('pi_card_height', '171.5 cm'), findsOneWidget);
      expect(inCard('pi_card_height', 'Entered by your care team'), findsOneWidget);
      expect(inCard('pi_card_height', 'December 15, 2026'), findsOneWidget);
      expect(inCard('pi_card_weight', '80 kg'), findsOneWidget);
      expect(inCard('pi_card_targets', 'Waiting for approval'), findsOneWidget);
      expect(find.textContaining('Approved'), findsNothing); // no approval without evidence
    });

    testWidgets('explicit "no known allergies" is saved as confirmed_none and the screen reloads', (tester) async {
      final b = FakeBackend();
      await pumpScreen(tester, b);
      await tapKey(tester, 'pi_edit_allergies');
      await tapKey(tester, 'pi_allergies_none');
      await tapKey(tester, 'pi_save');
      expect(b.writes.single.$2, '/api/v1/me/patient-info/allergies');
      expect(b.writes.single.$3, {'confirmed_none': true, 'allergens': [], 'other_allergies': []});
      expect(find.text('Saved.'), findsOneWidget);
      expect(b.loads, 2);
      expect(inCard('pi_card_allergies', 'No known allergies'), findsOneWidget);
      expect(inCard('pi_card_allergies', 'Waiting for doctor review'), findsOneWidget);
    });

    testWidgets('no answer, or "I have allergies" with an empty list, is never sent', (tester) async {
      final b = FakeBackend();
      await pumpScreen(tester, b);
      await tapKey(tester, 'pi_edit_allergies');
      await tapKey(tester, 'pi_save');
      expect(find.text('Please choose an answer.'), findsOneWidget);
      await tapKey(tester, 'pi_allergies_some');
      await tapKey(tester, 'pi_save');
      expect(find.textContaining('Choose at least one allergy'), findsOneWidget);
      expect(b.writes, isEmpty);
    });

    testWidgets('allergies with details and an "other" entry', (tester) async {
      final b = FakeBackend();
      await pumpScreen(tester, b);
      await tapKey(tester, 'pi_edit_allergies');
      await tapKey(tester, 'pi_allergies_some');
      await tapKey(tester, 'pi_code_sesame');
      await tester.enterText(find.byKey(const Key('pi_details_sesame')), 'SYNTHETIC: rash');
      await scrollTo(tester, find.byKey(const Key('pi_other_input')));
      await tester.enterText(find.byKey(const Key('pi_other_input')), 'SYNTHETIC kiwi');
      await tapKey(tester, 'pi_other_add');
      await tapKey(tester, 'pi_save');
      expect(b.writes.single.$3, {
        'confirmed_none': false,
        'allergens': [
          {'code': 'sesame', 'details': 'SYNTHETIC: rash'},
        ],
        'other_allergies': ['SYNTHETIC kiwi'],
      });
    });

    testWidgets('a restriction needs an explicit preference / medical choice', (tester) async {
      final b = FakeBackend();
      await pumpScreen(tester, b);
      await tapKey(tester, 'pi_edit_restrictions');
      await tapKey(tester, 'pi_restrictions_some');
      await tapKey(tester, 'pi_code_vegetarian');
      await tapKey(tester, 'pi_save');
      expect(find.textContaining('personal preference or medically required'), findsOneWidget);
      expect(b.writes, isEmpty);
      await tapKey(tester, 'pi_kind_vegetarian_medical');
      await tapKey(tester, 'pi_save');
      expect(b.writes.single.$2, '/api/v1/me/patient-info/dietary-restrictions');
      expect(b.writes.single.$3, {
        'confirmed_none': false,
        'restrictions': [
          {'code': 'vegetarian', 'kind': 'medical', 'details': ''},
        ],
        'other_restrictions': [],
      });
    });

    testWidgets('sex: never preselected, saved only when chosen', (tester) async {
      final b = FakeBackend();
      await pumpScreen(tester, b);
      await tapKey(tester, 'pi_edit_sex');
      for (final v in kSexValues) {
        final radio = tester.widget<RadioListTile<String>>(find.byKey(Key('pi_sex_$v')));
        expect(RadioGroup.maybeOf<String>(tester.element(find.byWidget(radio)))?.groupValue, isNull);
      }
      await tapKey(tester, 'pi_save');
      expect(find.text('Please choose an answer.'), findsOneWidget);
      await tapKey(tester, 'pi_sex_declined');
      await tapKey(tester, 'pi_save');
      expect(b.writes.single.$3, {'value': 'declined'});
    });

    testWidgets('height: invalid values and a missing date are refused before sending', (tester) async {
      final b = FakeBackend();
      await pumpScreen(tester, b);
      await tapKey(tester, 'pi_edit_height');
      await tapKey(tester, 'pi_save');
      expect(find.text('Enter a number above 0 and up to 500.'), findsOneWidget);
      expect(find.text('Choose the day it was measured.'), findsOneWidget);
      for (final bad in ['0', '501', 'abc']) {
        await tester.enterText(find.byKey(const Key('pi_value')), bad);
        await tapKey(tester, 'pi_save');
        expect(find.text('Enter a number above 0 and up to 500.'), findsOneWidget, reason: bad);
      }
      expect(b.writes, isEmpty);
      await tester.enterText(find.byKey(const Key('pi_value')), '172.5');
      await tapKey(tester, 'pi_date');
      await tester.tap(find.text('3'));
      await tester.tap(find.text('OK'));
      await tester.pumpAndSettle();
      await tapKey(tester, 'pi_save');
      expect(b.writes.single.$2, '/api/v1/me/patient-info/measurements');
      expect(b.writes.single.$3, {'kind': 'height', 'value': 172.5, 'unit': 'cm', 'measured_on': '2027-01-03'});
      await scrollTo(tester, find.byKey(const Key('pi_card_height')));
      expect(inCard('pi_card_height', '172.5 cm'), findsOneWidget);
    });

    testWidgets('the backend\'s refusal (422) and an authorization failure (403) keep the form open', (tester) async {
      final b = FakeBackend();
      await pumpScreen(tester, b);
      await tapKey(tester, 'pi_edit_sex');
      await tapKey(tester, 'pi_sex_female');
      b.failSave = 422;
      await tapKey(tester, 'pi_save');
      expect(find.textContaining('didn’t accept these details'), findsOneWidget);
      b.failSave = 403;
      await tapKey(tester, 'pi_save');
      expect(find.textContaining('only be entered from a patient account'), findsOneWidget);
      expect(find.byKey(const Key('pi_save')), findsOneWidget); // still on the form
      await tapKey(tester, 'pi_save');
      expect(b.writes.last.$3, {'value': 'female'});
      expect(find.text('Saved.'), findsOneWidget);
    });

    testWidgets('a network error while saving is shown and the same answer can be sent again', (tester) async {
      final b = FakeBackend();
      await pumpScreen(tester, b);
      await tapKey(tester, 'pi_edit_restrictions');
      await tapKey(tester, 'pi_restrictions_none');
      b.failSave = 0;
      await tapKey(tester, 'pi_save');
      expect(find.byKey(const Key('pi_form_error')), findsOneWidget);
      expect(find.textContaining('Can’t reach the DMS server'), findsOneWidget);
      await tapKey(tester, 'pi_save');
      expect(find.text('Saved.'), findsOneWidget);
    });

    testWidgets('loading fails: expired session and no connection, then retry', (tester) async {
      final b = FakeBackend()..failLoad = 401;
      await pumpScreen(tester, b);
      expect(find.byKey(const Key('pi_error')), findsOneWidget);
      expect(find.textContaining('session has ended'), findsOneWidget);
      b.failLoad = 0;
      await tester.tap(find.text('Try again'));
      await tester.pumpAndSettle();
      expect(find.textContaining('Can’t reach the DMS server'), findsOneWidget);
      await tester.tap(find.text('Try again'));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('pi_error')), findsNothing);
      expect(find.byKey(const Key('pi_card_allergies')), findsOneWidget);
    });

    testWidgets('diabetes type: doctor-confirmed vs patient-reported are shown separately', (tester) async {
      final b = FakeBackend()
        ..gmp = view(
          diabetes: {'status': 'provided', 'source': 'doctor_consultation'},
          reported: 'type2',
          confirmed: 'Type 2',
        );
      await pumpScreen(tester, b);
      await scrollTo(tester, find.byKey(const Key('pi_card_diabetes_type')));
      expect(inCard('pi_card_diabetes_type', 'Your answer: Type 2'), findsOneWidget);
      expect(inCard('pi_card_diabetes_type', 'Your doctor’s record: Type 2'), findsOneWidget);
      expect(inCard('pi_card_diabetes_type', 'Confirmed by your doctor'), findsOneWidget);
    });

    testWidgets('diabetes type: patient-reported only is labelled as the patient\'s answer', (tester) async {
      final b = FakeBackend()
        ..gmp = view(diabetes: {'status': 'provided', 'source': 'patient_app_registration'}, reported: 'type1');
      await pumpScreen(tester, b);
      await scrollTo(tester, find.byKey(const Key('pi_card_diabetes_type')));
      expect(inCard('pi_card_diabetes_type', 'From your answer'), findsOneWidget);
      expect(inCard('pi_card_diabetes_type', 'Your doctor’s record: not recorded'), findsOneWidget);
      expect(inCard('pi_card_diabetes_type', 'Confirmed'), findsNothing);
    });

    testWidgets('diabetes type: a disagreement is shown as unresolved, nothing is chosen', (tester) async {
      final b = FakeBackend()
        ..gmp = view(
          diabetes: {'status': 'unknown', 'source': 'conflict_patient_vs_doctor'},
          reported: 'type1',
          confirmed: 'type2',
        );
      await pumpScreen(tester, b);
      await scrollTo(tester, find.byKey(const Key('pi_card_diabetes_type')));
      expect(inCard('pi_card_diabetes_type', 'Answers differ'), findsOneWidget);
      expect(inCard('pi_card_diabetes_type', 'Your answer: Type 1'), findsOneWidget);
      expect(inCard('pi_card_diabetes_type', 'Your doctor’s record: Type 2'), findsOneWidget);
      expect(inCard('pi_card_diabetes_type', 'treat the type as unknown'), findsOneWidget);
    });

    testWidgets('an "other" allergy: meal plans cannot check it, as the backend reports', (tester) async {
      final b = FakeBackend()
        ..sections['allergies'] = section({
          'confirmed_none': false,
          'allergens': [],
          'other_allergies': ['SYNTHETIC kiwi'],
        }, role: 'clinician', review: 'clinician_entered')
        ..gmp = view(allergies: {'status': 'unknown', 'source': 'allergy_outside_supported_codes'});
      await pumpScreen(tester, b);
      expect(inCard('pi_card_allergies', 'Other: SYNTHETIC kiwi'), findsOneWidget);
      expect(inCard('pi_card_allergies', 'can only check the listed items'), findsOneWidget);
      expect(inCard('pi_card_allergies', 'Entered by your care team'), findsWidgets);
      // changing a care-team / reviewed answer warns that it will need a new review
      await tapKey(tester, 'pi_edit_allergies');
      expect(find.textContaining('will need to review it again'), findsOneWidget);
    });

    testWidgets('approved nutrition targets are shown only with the backend\'s approval', (tester) async {
      final b = FakeBackend()
        ..gmp = view(targets: {'status': 'provided', 'source': 'clinician_entered'})
        ..current = {'id': 't1', 'status': 'approved', 'approved_at': '2026-12-22T09:00:00Z'};
      await pumpScreen(tester, b);
      await scrollTo(tester, find.byKey(const Key('pi_card_targets')));
      expect(inCard('pi_card_targets', 'Approved'), findsOneWidget);
      expect(inCard('pi_card_targets', 'approved your nutrition targets on'), findsOneWidget);
      expect(inCard('pi_card_targets', 'can’t change them here'), findsOneWidget);
      expect(find.byKey(const Key('pi_edit_targets')), findsNothing); // read only
    });

    for (final size in const [Size(360, 640), Size(390, 844)]) {
      testWidgets('Arabic, right to left, ${size.width.toInt()} px: no overflow, every card reachable', (tester) async {
        final b = FakeBackend()
          ..sections['allergies'] = section({
            'confirmed_none': false,
            'allergens': [
              {'code': 'cereals_containing_gluten', 'details': ''},
            ],
            'other_allergies': [],
          })
          ..gmp = view(
            allergies: {'status': 'unknown', 'source': 'patient_reported_unreviewed'},
            diabetes: {'status': 'unknown', 'source': 'conflict_patient_vs_doctor'},
            reported: 'type1',
            confirmed: 'type2',
          );
        tester.view.physicalSize = size;
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.reset);
        await tester.pumpWidget(app(b, locale: const Locale('ar')));
        await tester.pumpAndSettle();
        expect(Directionality.of(tester.element(find.byKey(const Key('pi_intro')))), TextDirection.rtl);
        expect(find.text('معلومات خطط الوجبات'), findsOneWidget);
        expect(inCard('pi_card_allergies', 'الحبوب المحتوية على الغلوتين'), findsOneWidget);
        expect(inCard('pi_card_allergies', 'بانتظار مراجعة الطبيب'), findsOneWidget);
        await scrollTo(tester, find.byKey(const Key('pi_card_targets')));
        expect(inCard('pi_card_diabetes_type', 'الإجابات مختلفة'), findsOneWidget);
        expect(tester.takeException(), isNull);
        await tester.scrollUntilVisible(find.byKey(const Key('pi_edit_weight')), -200,
            scrollable: find.byType(Scrollable).first);
        await tester.tap(find.byKey(const Key('pi_edit_weight')));
        await tester.pumpAndSettle();
        expect(find.text('الوزن'), findsWidgets);
        expect(tester.takeException(), isNull);
      });
    }

    testWidgets('English on a narrow phone (360 px): no overflow in the overview or a form', (tester) async {
      final b = FakeBackend();
      tester.view.physicalSize = const Size(360, 640);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(app(b));
      await tester.pumpAndSettle();
      await scrollTo(tester, find.byKey(const Key('pi_card_targets')));
      expect(tester.takeException(), isNull);
      await tester.drag(find.byType(Scrollable).first, const Offset(0, 4000));
      await tester.pumpAndSettle();
      await tapKey(tester, 'pi_edit_restrictions');
      await tapKey(tester, 'pi_restrictions_some');
      await tapKey(tester, 'pi_code_lactose_free');
      expect(tester.takeException(), isNull);
    });
  });
}
