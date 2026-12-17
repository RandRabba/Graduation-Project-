// Push notifications from the doctor (lib/push.dart): the device is registered for the signed-in patient with the
// backend, again on a new token, removed at sign-out; a notification opens the chat or shows a short notice, never
// when the chat is already on screen. Firebase Cloud Messaging and the backend are fakes.
import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/push.dart';

class FakeMessaging implements PushMessaging {
  final refresh = StreamController<String>.broadcast();
  final foreground = StreamController<PushEvent>.broadcast();
  final opened = StreamController<PushEvent>.broadcast();
  String? token = 'fcm-token-1';
  PushEvent? initial;
  var permissionAsked = 0, deleted = 0;

  @override
  Future<bool> requestPermission() async {
    permissionAsked++;
    return true;
  }

  @override
  Future<String?> getToken() async => token;
  @override
  Stream<String> get onTokenRefresh => refresh.stream;
  @override
  Stream<PushEvent> get onForeground => foreground.stream;
  @override
  Stream<PushEvent> get onOpened => opened.stream;
  @override
  Future<PushEvent?> initialOpened() async => initial;
  @override
  Future<void> deleteToken() async => deleted++;
}

const doctorMessage = PushEvent(type: 'doctor_message', messageId: 'm1');

class Harness {
  Harness({this.status = 204}) {
    push = PushNotifications(
      messaging: messaging,
      registry: DeviceRegistry(
        idToken: () async => idToken,
        baseUrl: 'http://backend/api/v1',
        client: MockClient((r) async {
          requests.add(r);
          return http.Response('', status);
        }),
      ),
      lang: () => lang,
      chatOnScreen: () => chatOnScreen,
      openChat: () => opens++,
      showNotice: () => notices++,
      createChannel: () async => channels++,
    );
  }

  final int status;
  final messaging = FakeMessaging();
  final requests = <http.Request>[];
  late final PushNotifications push;
  String? idToken = 'id-token-patient';
  String lang = 'ar';
  bool chatOnScreen = false;
  var opens = 0, notices = 0, channels = 0;

  Map<String, dynamic> body(int i) =>
      jsonDecode(requests[i].body) as Map<String, dynamic>;
}

Future<void> settle() => Future<void>.delayed(Duration.zero);

void main() {
  test(
    'after sign-in: permission, channel, and this device registered for the patient with their own token',
    () async {
      final h = Harness();
      await h.push.signedIn();
      expect(h.messaging.permissionAsked, 1);
      expect(h.channels, 1);
      expect(h.requests, hasLength(1));
      final r = h.requests.single;
      expect(
        (r.method, r.url.toString()),
        ('PUT', 'http://backend/api/v1/me/devices'),
      );
      expect(r.headers['Authorization'], 'Bearer id-token-patient');
      expect(h.body(0), {
        'token': 'fcm-token-1',
        'lang': 'ar',
        'platform': 'android',
      });
      expect(h.push.token, 'fcm-token-1');

      // signing in again (the app was reopened) sets nothing up twice
      await h.push.signedIn();
      expect(h.requests, hasLength(1));
    },
  );

  test('a new token from Firebase is registered again', () async {
    final h = Harness()..lang = 'en';
    await h.push.signedIn();
    h.messaging.refresh.add('fcm-token-2');
    await settle();
    expect(h.requests, hasLength(2));
    expect(h.body(1), {
      'token': 'fcm-token-2',
      'lang': 'en',
      'platform': 'android',
    });
    expect(h.push.token, 'fcm-token-2');
  });

  test(
    'app open: a short notice on another screen, nothing when the chat is on screen',
    () async {
      final h = Harness();
      await h.push.signedIn();
      h.messaging.foreground.add(doctorMessage);
      await settle();
      expect(h.notices, 1);
      h.chatOnScreen = true;
      h.messaging.foreground.add(doctorMessage);
      await settle();
      expect(h.notices, 1, reason: 'the chat updates by itself');
      h.chatOnScreen = false;
      h.messaging.foreground.add(const PushEvent(type: 'something_else'));
      await settle();
      expect(h.notices, 1);
      expect(h.opens, 0, reason: 'never opens the chat by itself');
    },
  );

  test(
    'a tapped notification opens the chat: from the background, and when the tap started the app',
    () async {
      final h = Harness();
      h.messaging.initial = doctorMessage;
      await h.push.signedIn();
      expect(h.opens, 1, reason: 'started by the tap');
      h.messaging.opened.add(doctorMessage);
      await settle();
      expect(h.opens, 2);
      h.chatOnScreen = true;
      h.messaging.opened.add(doctorMessage);
      await settle();
      expect(h.opens, 2, reason: 'already on screen');
    },
  );

  test(
    'sign-out: the device is removed with the token taken before signing out, then nothing more happens',
    () async {
      final h = Harness();
      await h.push.signedIn();
      await h.push.signingOut();
      h.idToken = null; // signed out now
      await h.push.lastRemoval;
      final r = h.requests.last;
      expect((r.method, r.url.path), ('POST', '/api/v1/me/devices/remove'));
      expect(r.headers['Authorization'], 'Bearer id-token-patient');
      expect(h.body(1), {'token': 'fcm-token-1'});
      expect(h.messaging.deleted, 1);
      expect(h.push.token, isNull);

      h.messaging.foreground.add(doctorMessage);
      h.messaging.opened.add(doctorMessage);
      h.messaging.refresh.add('fcm-token-3');
      await settle();
      expect((h.notices, h.opens, h.requests.length), (0, 0, 2));
    },
  );

  test(
    'the backend refusing or being away never breaks sign-in or sign-out',
    () async {
      final h = Harness(status: 503);
      await h.push.signedIn();
      expect(h.requests, hasLength(1));
      expect(
        h.push.token,
        'fcm-token-1',
        reason: 'kept, so it is still removed at sign-out',
      );
      await h.push.signingOut();
      await h.push.lastRemoval;
      expect(h.messaging.deleted, 1);
    },
  );

  test(
    'no token yet (e.g. no Google Play services): nothing registered, nothing breaks',
    () async {
      final h = Harness();
      h.messaging.token = null;
      await h.push.signedIn();
      expect(h.requests, isEmpty);
      await h.push.signingOut();
      expect(h.messaging.deleted, 0);
    },
  );

  test(
    'the device registry answers errors as app errors and never sends without a sign-in',
    () async {
      final registry = DeviceRegistry(
        idToken: () async => null,
        baseUrl: 'http://backend/api/v1',
        client: MockClient((_) async => http.Response('', 204)),
      );
      expect(registry.register('t', 'en'), throwsA(isA<AppException>()));
      final refused = DeviceRegistry(
        idToken: () async => 'x',
        baseUrl: 'http://backend/api/v1',
        client: MockClient((_) async => http.Response('{"detail":"x"}', 422)),
      );
      expect(refused.register('t', 'fr'), throwsA(isA<AppException>()));
    },
  );

  test('a notification carries only what it is about', () {
    final e = PushEvent.fromData({
      'type': 'doctor_message',
      'messageId': 'abc',
      'text': 'ignored',
    });
    expect((e.isDoctorMessage, e.messageId), (true, 'abc'));
    expect(PushEvent.fromData(const {}).isDoctorMessage, isFalse);
  });
}
