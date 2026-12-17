/// Android push notifications when the doctor writes (Firebase Cloud Messaging).
///
/// The backend sends them (backend/app/services/push.py) once the doctor's message is stored; this app never sends
/// any and holds no server key. Here the app:
/// * asks for the notification permission (Android 13 and newer), creates the Android channel
///   [kDoctorChannelId], and registers this device's FCM token for the signed-in patient with the backend
///   (`PUT /me/devices`, the patient's own Firebase ID token), again when Firebase renews the token;
/// * removes the device at sign-out (`POST /me/devices/remove`), so the next account on this phone does not get
///   the previous one's notifications;
/// * opens the chat with the doctor when a notification is tapped: from the background, and when the tap started
///   the app (after the sign-in is restored, so only the signed-in patient's own conversation is ever shown);
/// * in the foreground, shows nothing when the chat is already on screen (it updates by itself), else a short
///   in-app notice with "Open".
/// The notification itself is private: "New message from your doctor", never the text.
/// Android only; elsewhere (Chrome, tests) nothing is set up.
library;

import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

import 'app_error.dart';
import 'doctor_link.dart' show kBackendUrl;

/// The Android channel of the doctor's messages (the backend sends to it).
const kDoctorChannelId = 'doctor_messages';

/// What a notification carries: what it is about, never the message.
class PushEvent {
  const PushEvent({required this.type, this.messageId});

  factory PushEvent.fromData(Map<String, dynamic> data) => PushEvent(
    type: data['type'] is String ? data['type'] as String : '',
    messageId: data['messageId'] is String ? data['messageId'] as String : null,
  );

  final String type;
  final String? messageId;

  bool get isDoctorMessage => type == 'doctor_message';
}

/// The parts of Firebase Cloud Messaging the app uses (replaced in tests).
abstract class PushMessaging {
  /// Asks for the permission to show notifications; true when allowed.
  Future<bool> requestPermission();
  Future<String?> getToken();
  Stream<String> get onTokenRefresh;

  /// Notifications that arrive while the app is open.
  Stream<PushEvent> get onForeground;

  /// A notification tapped while the app was in the background.
  Stream<PushEvent> get onOpened;

  /// The notification whose tap started the app, if any.
  Future<PushEvent?> initialOpened();

  Future<void> deleteToken();
}

/// This patient's devices at the backend.
class DeviceRegistry {
  DeviceRegistry({
    required this.idToken,
    http.Client? client,
    String? baseUrl,
    this.timeout = const Duration(seconds: 15),
  }) : _client = client ?? http.Client(),
       baseUrl = baseUrl ?? kBackendUrl;

  final Future<String?> Function() idToken;
  final http.Client _client;
  final String baseUrl;
  final Duration timeout;

  Future<void> _send(
    String method,
    String path,
    Map<String, Object?> body, {
    String? bearer,
  }) async {
    final token = bearer ?? await idToken();
    if (token == null) throw const AppException('error_generic');
    final request = http.Request(method, Uri.parse('$baseUrl$path'))
      ..headers.addAll({
        'Authorization': 'Bearer $token',
        'Content-Type': 'application/json',
      })
      ..body = jsonEncode(body);
    final response = await http.Response.fromStream(
      await _client.send(request).timeout(timeout),
    );
    if (response.statusCode >= 300) {
      throw AppException(
        response.statusCode >= 500 ? 'error_network' : 'error_generic',
      );
    }
  }

  /// This device now gets this patient's notifications, in [lang] ('en' or 'ar').
  Future<void> register(String token, String lang) => _send(
    'PUT',
    '/me/devices',
    {'token': token, 'lang': lang == 'ar' ? 'ar' : 'en', 'platform': 'android'},
  );

  /// This device stops getting this patient's notifications. [bearer]: an ID token taken before the sign-out.
  Future<void> remove(String token, {String? bearer}) =>
      _send('POST', '/me/devices/remove', {'token': token}, bearer: bearer);
}

/// Push notifications for the signed-in patient (see the library comment).
class PushNotifications {
  PushNotifications({
    required this.messaging,
    required this.registry,
    required this.lang,
    required this.chatOnScreen,
    required this.openChat,
    required this.showNotice,
    this.createChannel,
  });

  final PushMessaging messaging;
  final DeviceRegistry registry;

  /// The app's language now ('en' or 'ar'), for the notification's text.
  final String Function() lang;

  /// True while the chat with the doctor is on screen.
  final bool Function() chatOnScreen;

  /// Opens the chat with the doctor (it shows the newest messages).
  final void Function() openChat;

  /// A short in-app notice that the doctor wrote, with a way to open the chat.
  final void Function() showNotice;

  /// Creates the Android channel (null in tests).
  final Future<void> Function()? createChannel;

  final _subs = <StreamSubscription<Object?>>[];
  String? _token;
  bool _active = false;

  /// The registered token (tests).
  String? get token => _token;

  /// After sign-in (or when the app starts signed in): permission, channel, token, listeners, and the tap that
  /// started the app. Never throws: without notifications the app works as before.
  Future<void> signedIn() async {
    if (_active) return;
    _active = true;
    try {
      await createChannel?.call();
      await messaging.requestPermission();
      _subs
        ..add(messaging.onTokenRefresh.listen(_register))
        ..add(messaging.onForeground.listen(_foreground))
        ..add(messaging.onOpened.listen(_opened));
      final token = await messaging.getToken();
      if (token != null) await _register(token);
      final first = await messaging.initialOpened();
      if (first != null && _active) _opened(first);
    } catch (e) {
      debugPrint('Push notifications not set up: ${e.runtimeType}');
    }
  }

  /// The removal started by the last [signingOut] (tests wait for it).
  Future<void> lastRemoval = Future<void>.value();

  /// Before sign-out (the ID token is still valid): this device stops getting this patient's notifications. Waits
  /// only for the ID token; the removal itself goes on after the sign-out ([lastRemoval]).
  Future<void> signingOut() async {
    _active = false;
    for (final s in _subs) {
      await s.cancel();
    }
    _subs.clear();
    final token = _token;
    _token = null;
    if (token == null) return;
    String? bearer;
    try {
      bearer = await registry.idToken();
    } catch (_) {}
    Future<void> work() async {
      try {
        await registry.remove(token, bearer: bearer);
      } catch (_) {
        // offline: the backend moves the device to whoever signs in on it next, and drops it once Firebase does
      }
      try {
        await messaging.deleteToken();
      } catch (_) {}
    }

    lastRemoval = work();
  }

  Future<void> _register(String token) async {
    if (!_active) return;
    try {
      await registry.register(token, lang());
      _token = token;
    } catch (e) {
      debugPrint('Device not registered: ${e.runtimeType}');
      _token = token; // still removed at sign-out
    }
  }

  void _foreground(PushEvent e) {
    if (!_active || !e.isDoctorMessage || chatOnScreen()) return;
    showNotice();
  }

  void _opened(PushEvent e) {
    if (!_active || !e.isDoctorMessage || chatOnScreen()) return;
    openChat();
  }
}
