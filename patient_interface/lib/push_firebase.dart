/// [PushMessaging] backed by Firebase Cloud Messaging, and the Android channel of the doctor's messages.
/// Android only (see push.dart).
library;

import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';

import 'push.dart';

/// Push notifications are set up on Android only.
bool get pushSupported =>
    !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

// The FCM registration token API (getToken / onTokenRefresh / deleteToken) is the one Android uses by default.
// firebase_messaging 17.2 marks it deprecated in favour of registration by Firebase Installation ID, which is off by
// default on Android and, once switched on, turns the token API off; the backend sends to tokens.
// ignore_for_file: deprecated_member_use
class FirebasePushMessaging implements PushMessaging {
  FirebaseMessaging get _m => FirebaseMessaging.instance;

  @override
  Future<bool> requestPermission() async {
    // Android 13 and newer ask the patient; older versions allow notifications by default.
    final s = await _m.requestPermission();
    return s.authorizationStatus == AuthorizationStatus.authorized ||
        s.authorizationStatus == AuthorizationStatus.provisional;
  }

  @override
  Future<String?> getToken() => _m.getToken();

  @override
  Stream<String> get onTokenRefresh => _m.onTokenRefresh;

  @override
  Stream<PushEvent> get onForeground =>
      FirebaseMessaging.onMessage.map((m) => PushEvent.fromData(m.data));

  @override
  Stream<PushEvent> get onOpened => FirebaseMessaging.onMessageOpenedApp.map(
    (m) => PushEvent.fromData(m.data),
  );

  @override
  Future<PushEvent?> initialOpened() async {
    final m = await _m.getInitialMessage();
    return m == null ? null : PushEvent.fromData(m.data);
  }

  @override
  Future<void> deleteToken() => _m.deleteToken();
}

/// Creates (or renames, in the app's language) the channel the backend sends the doctor's messages to: high
/// importance (it pops up), and private on the lock screen.
Future<void> createDoctorChannel(String name, String description) async {
  final android = FlutterLocalNotificationsPlugin()
      .resolvePlatformSpecificImplementation<
        AndroidFlutterLocalNotificationsPlugin
      >();
  await android?.createNotificationChannel(
    AndroidNotificationChannel(
      kDoctorChannelId,
      name,
      description: description,
      importance: Importance.high,
    ),
  );
}
