// Saving the phone's IANA time zone through the backend: TimeZoneService (HTTP), TimeZoneSync
// (detect, compare, save, never fail the sign-in) and AuthSession's background save after sign-in.
// Reuses the hand-written Firebase fakes of auth_email_change_test.dart and http's MockClient.
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/auth.dart';
import 'package:patient_interface/time_zone_sync.dart';

import 'auth_email_change_test.dart' show FakeAuth, FakeDb, FakeUser;

/// The backend, answering [status] with [body]; remembers the requests.
class Backend {
  Backend(this.status, [this.body = const {}]);
  int status;
  Object body;
  final requests = <http.Request>[];
  late final client = MockClient((r) async {
    requests.add(r);
    return http.Response(jsonEncode(body), status);
  });
  TimeZoneService service({Future<String?> Function()? idToken}) =>
      TimeZoneService(
        idToken: idToken ?? () async => 'id-p1',
        client: client,
        baseUrl: 'http://dms.test/api/v1',
      );

  /// What the backend answers when [name] was saved.
  static Map<String, Object?> saved(String name) => {
    'timeZone': name,
    'source': 'saved',
    'fallbackReason': null,
  };
}

TimeZoneSync syncWith(Backend b, String device) =>
    TimeZoneSync(detect: () async => device, service: b.service);

Matcher failsWith(String key) =>
    throwsA(isA<AppException>().having((e) => e.key, 'key', key));

Future<AuthSession> signIn(
  FakeDb db, {
  required TimeZoneSync? sync,
  String? savedZone,
}) async {
  final auth = FakeAuth()
    ..currentUser = FakeUser(uid: 'p1', email: 'patient1@example.com');
  db.docs['users/p1'] = {
    'role': 'patient',
    'email': 'patient1@example.com',
    'fullName': 'Patient One',
    'timeZone': ?savedZone,
  };
  final session = AuthSession(auth: auth, firestore: db, timeZoneSync: sync);
  await session.restore();
  return session;
}

void main() {
  group('looksLikeTimeZone', () {
    test('IANA-shaped names pass, the rest is never sent', () {
      for (final ok in [
        'Asia/Hebron',
        'Europe/Berlin',
        'America/Argentina/Buenos_Aires',
        'UTC',
        'Etc/GMT+3',
      ]) {
        expect(looksLikeTimeZone(ok), isTrue, reason: ok);
      }
      for (final bad in [
        '',
        ' Asia/Hebron',
        'Asia/Hebron ',
        '+03:00',
        'Asia//Hebron',
        '/Asia/Hebron',
        'Asia/Hebron/',
        '../etc/passwd',
        'Asia/${'x' * 70}',
      ]) {
        expect(looksLikeTimeZone(bad), isFalse, reason: bad);
      }
    });
  });

  group('TimeZoneService', () {
    test('PUT /me/time-zone with the ID token; answers the saved zone', () async {
      final b = Backend(200, Backend.saved('Asia/Hebron'));
      expect(await b.service().save('Asia/Hebron'), 'Asia/Hebron');
      final req = b.requests.single;
      expect(req.method, 'PUT');
      expect(req.url.toString(), 'http://dms.test/api/v1/me/time-zone');
      expect(req.headers['Authorization'], 'Bearer id-p1');
      expect(jsonDecode(req.body), {'timeZone': 'Asia/Hebron'});
    });

    for (final (status, key) in [
      (401, 'session_expired'),
      (403, 'error_generic'),
      (422, 'error_generic'),
      (503, 'error_server'),
    ]) {
      test('$status -> $key', () async {
        await expectLater(
          Backend(status, {'detail': 'x'}).service().save('Europe/Berlin'),
          failsWith(key),
        );
      });
    }

    test('an answer that is not a saved zone is an error', () async {
      await expectLater(
        Backend(200, {
          'timeZone': 'Asia/Hebron',
          'source': 'fallback',
          'fallbackReason': 'not_set',
        }).service().save('Europe/Berlin'),
        failsWith('error_generic'),
      );
    });

    test('no connection -> error_network', () async {
      final s = TimeZoneService(
        idToken: () async => 'id-p1',
        client: MockClient((_) async => throw http.ClientException('offline')),
        baseUrl: 'http://dms.test/api/v1',
      );
      await expectLater(s.save('Europe/Berlin'), failsWith('error_network'));
    });

    test('signed out -> session_expired, nothing sent', () async {
      final b = Backend(200, Backend.saved('Europe/Berlin'));
      await expectLater(
        b.service(idToken: () async => null).save('Europe/Berlin'),
        failsWith('session_expired'),
      );
      expect(b.requests, isEmpty);
    });
  });

  group('TimeZoneSync', () {
    test('no saved zone: saves the phone\'s', () async {
      final b = Backend(200, Backend.saved('Europe/Berlin'));
      expect(await syncWith(b, 'Europe/Berlin').sync(null), 'Europe/Berlin');
      expect(b.requests, hasLength(1));
    });

    test('a different saved zone is replaced by the phone\'s', () async {
      final b = Backend(200, Backend.saved('America/New_York'));
      expect(
        await syncWith(b, 'America/New_York').sync('Asia/Hebron'),
        'America/New_York',
      );
      expect(jsonDecode(b.requests.single.body), {
        'timeZone': 'America/New_York',
      });
    });

    test('the same zone is not sent again', () async {
      final b = Backend(200, Backend.saved('Asia/Hebron'));
      expect(await syncWith(b, 'Asia/Hebron').sync('Asia/Hebron'), 'Asia/Hebron');
      expect(b.requests, isEmpty);
    });

    test('a zone that cannot be read changes nothing', () async {
      final b = Backend(200, Backend.saved('Europe/Berlin'));
      final s = TimeZoneSync(
        detect: () async => throw Exception('no plugin'),
        service: b.service,
      );
      expect(await s.sync('Asia/Hebron'), 'Asia/Hebron');
      expect(await s.sync(null), isNull);
      expect(b.requests, isEmpty);
    });

    test('a name that is not IANA-shaped is never sent', () async {
      final b = Backend(200, Backend.saved('Europe/Berlin'));
      for (final junk in ['', '+03:00', 'GMT +3', '../etc/passwd']) {
        expect(await syncWith(b, junk).sync(null), isNull, reason: junk);
      }
      expect(b.requests, isEmpty);
    });

    test('a refusal or no backend keeps what was saved', () async {
      for (final b in [
        Backend(422, {'detail': []}),
        Backend(503, {'detail': 'x'}),
        Backend(401, {'detail': 'x'}),
      ]) {
        expect(await syncWith(b, 'Mars/Base').sync('Asia/Hebron'), 'Asia/Hebron');
        expect(b.requests, hasLength(1));
      }
      final offline = TimeZoneSync(
        detect: () async => 'Europe/Berlin',
        service: () => TimeZoneService(
          idToken: () async => 'id-p1',
          client: MockClient((_) async => throw http.ClientException('off')),
          baseUrl: 'http://dms.test/api/v1',
        ),
      );
      expect(await offline.sync(null), isNull);
    });
  });

  group('AuthSession', () {
    test('after sign-in the phone\'s zone is saved through the backend, '
        'not written to Firestore by the app', () async {
      final db = FakeDb(), b = Backend(200, Backend.saved('Europe/Berlin'));
      final session = await signIn(db, sync: syncWith(b, 'Europe/Berlin'));
      expect(session.status, AuthStatus.signedIn);
      expect(session.timeZone, isNull); // a profile made before time zones
      await session.timeZoneSaved;
      expect(session.timeZone, 'Europe/Berlin');
      expect(b.requests.single.headers['Authorization'], 'Bearer id-p1');
      expect(db.updates, isEmpty);
      expect(db.docs['users/p1']!.containsKey('timeZone'), isFalse);
    });

    test('the saved zone is read from the profile; the same zone is not sent', () async {
      final db = FakeDb(), b = Backend(200, Backend.saved('Asia/Hebron'));
      final session = await signIn(
        db,
        sync: syncWith(b, 'Asia/Hebron'),
        savedZone: 'Asia/Hebron',
      );
      expect(session.timeZone, 'Asia/Hebron');
      await session.timeZoneSaved;
      expect(b.requests, isEmpty);
    });

    test('the sign-in does not wait for or fail because of the backend', () async {
      final db = FakeDb(), b = Backend(503, {'detail': 'down'});
      final session = await signIn(
        db,
        sync: syncWith(b, 'Europe/Berlin'),
        savedZone: 'Asia/Hebron',
      );
      expect(session.status, AuthStatus.signedIn);
      await session.timeZoneSaved;
      expect(session.timeZone, 'Asia/Hebron');
    });

    test('without the plugin (tests, unsupported platform) nothing is sent and '
        'the sign-in works', () async {
      final session = await signIn(FakeDb(), sync: null); // the real TimeZoneSync.device
      expect(session.status, AuthStatus.signedIn);
      await session.timeZoneSaved;
      expect(session.timeZone, isNull);
    });

    test('signing out forgets the zone', () async {
      final session = await signIn(
        FakeDb(),
        sync: syncWith(Backend(200), 'Asia/Hebron'),
        savedZone: 'Asia/Hebron',
      );
      await session.timeZoneSaved;
      await session.signOut();
      expect(session.timeZone, isNull);
    });
  });
}
