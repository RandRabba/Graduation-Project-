import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/doctor_link.dart';

http.Response jsonResponse(int status, Object body) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json'},
);

Matcher failsWith(String key) =>
    throwsA(isA<AppException>().having((e) => e.key, 'key', key));

void main() {
  group('normalizeLinkCode', () {
    test('accepts what people type', () {
      for (final typed in [
        'DMS-2345-6789-AB',
        'dms-2345-6789-ab',
        'dms 2345 6789 ab',
        'DMS23456789AB',
        '  DMS-2345-6789-AB \n',
      ]) {
        expect(normalizeLinkCode(typed), 'DMS-2345-6789-AB', reason: typed);
      }
    });

    test('rejects everything that cannot be a code', () {
      for (final typed in [
        '',
        'hello',
        'DMS-2345-6789',
        'DMS-2345-6789-ABC',
        'XYZ-2345-6789-AB',
        'DMS-0345-6789-AB', // 0, 1, I, L and O are never in a code
        'DMS-1345-6789-AB',
        'DMS-2345-6789-AI',
        'DMS-2345-6789-AO',
      ]) {
        expect(normalizeLinkCode(typed), isNull, reason: typed);
      }
    });
  });

  group('DoctorLinkService.redeem', () {
    DoctorLinkService service(
      MockClient client, {
      Future<String?> Function()? token,
      Duration timeout = const Duration(seconds: 5),
    }) => DoctorLinkService(
      idToken: token ?? () async => 'token-1',
      client: client,
      baseUrl: 'http://backend.test/api/v1',
      timeout: timeout,
    );

    test('sends the normalized code with the patient token', () async {
      late http.Request seen;
      final svc = service(
        MockClient((request) async {
          seen = request;
          return jsonResponse(200, {'alreadyLinked': false, 'doctorName': ' Dr. Roa '});
        }),
      );
      final result = await svc.redeem('dms 2345 6789 ab');
      expect(seen.method, 'POST');
      expect(seen.url.toString(), 'http://backend.test/api/v1/link-codes/redeem');
      expect(seen.headers['Authorization'], 'Bearer token-1');
      expect(jsonDecode(seen.body), {'code': 'DMS-2345-6789-AB'});
      expect(result.doctorName, 'Dr. Roa');
      expect(result.alreadyLinked, isFalse);
    });

    test('reads an Arabic doctor name as UTF-8', () async {
      final svc = service(
        MockClient(
          (_) async =>
              jsonResponse(200, {'alreadyLinked': true, 'doctorName': 'د. رؤى'}),
        ),
      );
      final result = await svc.redeem('DMS-2345-6789-AB');
      expect(result.doctorName, 'د. رؤى');
      expect(result.alreadyLinked, isTrue);
    });

    test('a doctor without a name gives an empty name', () async {
      final svc = service(
        MockClient((_) async => jsonResponse(200, {'alreadyLinked': false, 'doctorName': ''})),
      );
      expect((await svc.redeem('DMS-2345-6789-AB')).doctorName, '');
    });

    test('a badly typed code never reaches the server', () async {
      var calls = 0;
      final svc = service(
        MockClient((_) async {
          calls++;
          return jsonResponse(200, {});
        }),
      );
      await expectLater(svc.redeem('DMS-0000-0000-00'), failsWith('err_code_format'));
      expect(calls, 0);
    });

    test('server answers become text keys', () async {
      final cases = {
        401: 'session_expired',
        403: 'error_generic',
        404: 'err_code_invalid',
        422: 'err_code_invalid',
        429: 'err_code_many',
        500: 'error_server',
        503: 'error_server',
      };
      for (final entry in cases.entries) {
        final svc = service(
          MockClient((_) async => jsonResponse(entry.key, {'detail': 'x'})),
        );
        await expectLater(
          svc.redeem('DMS-2345-6789-AB'),
          failsWith(entry.value),
          reason: '${entry.key}',
        );
      }
    });

    test('an answer that is not the expected JSON is an error', () async {
      for (final body in [
        http.Response('not json', 200),
        http.Response('[]', 200),
        http.Response('', 200),
      ]) {
        final svc = service(MockClient((_) async => body));
        await expectLater(svc.redeem('DMS-2345-6789-AB'), failsWith('error_generic'));
      }
    });

    test('no connection, or no answer in time, is a network error', () async {
      final down = service(
        MockClient((_) async => throw http.ClientException('Failed to fetch')),
      );
      await expectLater(down.redeem('DMS-2345-6789-AB'), failsWith('error_network'));

      final slow = service(
        MockClient((_) async {
          await Future<void>.delayed(const Duration(milliseconds: 300));
          return jsonResponse(200, {'alreadyLinked': false, 'doctorName': ''});
        }),
        timeout: const Duration(milliseconds: 20),
      );
      await expectLater(slow.redeem('DMS-2345-6789-AB'), failsWith('error_network'));
    });

    test('signed out, or a token that cannot be read', () async {
      var calls = 0;
      final client = MockClient((_) async {
        calls++;
        return jsonResponse(200, {});
      });
      await expectLater(
        service(client, token: () async => null).redeem('DMS-2345-6789-AB'),
        failsWith('session_expired'),
      );
      await expectLater(
        service(client, token: () async => throw StateError('x')).redeem('DMS-2345-6789-AB'),
        failsWith('error_generic'),
      );
      expect(calls, 0);
    });
  });
}
