import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_timezone/flutter_timezone.dart';
import 'package:timezone/data/latest_all.dart' as tzdata;
import 'package:timezone/timezone.dart' as tz;
import 'models.dart';

/// Schedules reminder notifications on the device.
abstract class ReminderScheduler {
  /// Asks for notification permission. Returns false if the user said no.
  Future<bool> requestPermission();

  /// Makes the device's schedule match [reminders] exactly: everything is
  /// cancelled first, then each enabled reminder is scheduled once.
  Future<void> sync(List<Reminder> reminders);

  Future<void> cancelAll();
}

/// Used in tests and on platforms without scheduled notifications.
class NoopReminderScheduler implements ReminderScheduler {
  @override
  Future<bool> requestPermission() async => true;
  @override
  Future<void> sync(List<Reminder> reminders) async {}
  @override
  Future<void> cancelAll() async {}
}

/// flutter_local_notifications on Android and iOS.
class LocalReminderScheduler implements ReminderScheduler {
  final _plugin = FlutterLocalNotificationsPlugin();
  Future<void>? _ready;

  static bool get supported =>
      !kIsWeb &&
      (defaultTargetPlatform == TargetPlatform.android ||
          defaultTargetPlatform == TargetPlatform.iOS);

  static const _details = NotificationDetails(
    android: AndroidNotificationDetails(
      'reminders',
      'Reminders',
      channelDescription: 'Your diabetes-care reminders',
      importance: Importance.high,
      priority: Priority.high,
    ),
    iOS: DarwinNotificationDetails(),
  );

  Future<void> _init() => _ready ??= () async {
    tzdata.initializeTimeZones();
    try {
      final zone = await FlutterTimezone.getLocalTimezone();
      tz.setLocalLocation(tz.getLocation(zone.identifier));
    } catch (_) {
      // unknown zone name: tz.local stays UTC — one-off reminders still fire on time, repeats follow UTC
    }
    await _plugin.initialize(
      settings: const InitializationSettings(
        android: AndroidInitializationSettings('@mipmap/ic_launcher'),
        // permission is asked when the patient first saves a reminder, not at launch
        iOS: DarwinInitializationSettings(
          requestAlertPermission: false,
          requestBadgePermission: false,
          requestSoundPermission: false,
        ),
      ),
    );
  }();

  @override
  Future<bool> requestPermission() async {
    await _init();
    final android = _plugin
        .resolvePlatformSpecificImplementation<
          AndroidFlutterLocalNotificationsPlugin
        >();
    if (android != null) {
      return await android.requestNotificationsPermission() ?? false;
    }
    final ios = _plugin
        .resolvePlatformSpecificImplementation<
          IOSFlutterLocalNotificationsPlugin
        >();
    return await ios?.requestPermissions(
          alert: true,
          badge: true,
          sound: true,
        ) ??
        false;
  }

  @override
  Future<void> sync(List<Reminder> reminders) async {
    await _init();
    await _plugin.cancelAll();
    final android = _plugin
        .resolvePlatformSpecificImplementation<
          AndroidFlutterLocalNotificationsPlugin
        >();
    // exact alarms need a permission the user may not have granted; inexact can be a few minutes late
    final exact = await android?.canScheduleExactNotifications() ?? true;
    for (final (r, next) in remindersToSchedule(reminders, DateTime.now())) {
      await _plugin.zonedSchedule(
        id: notificationId(r.id!),
        scheduledDate: tz.TZDateTime.from(next, tz.local),
        notificationDetails: _details,
        androidScheduleMode: exact
            ? AndroidScheduleMode.exactAllowWhileIdle
            : AndroidScheduleMode.inexactAllowWhileIdle,
        title: r.title,
        body: r.description.isEmpty ? null : r.description,
        matchDateTimeComponents: switch (r.repeat) {
          ReminderRepeat.none => null,
          ReminderRepeat.daily => DateTimeComponents.time,
          ReminderRepeat.weekly => DateTimeComponents.dayOfWeekAndTime,
        },
      );
    }
  }

  @override
  Future<void> cancelAll() async {
    await _init();
    await _plugin.cancelAll();
  }
}

/// What [ReminderScheduler.sync] schedules: each saved reminder that is on, not done and
/// still has a time ahead of [now] (a one-off in the past has already rung), with that time.
List<(Reminder, DateTime)> remindersToSchedule(
  List<Reminder> reminders,
  DateTime now,
) => [
  for (final r in reminders)
    if (r.id != null && r.enabled && !r.completed)
      if (r.nextAfter(now) case final next?) (r, next),
];

/// Stable notification id for a reminder: the 32-bit FNV-1a hash of the whole reminder id,
/// kept to 31 bits so it is a positive Android `int`. The same id always gives the same
/// number (unlike [String.hashCode]), so rescheduling replaces rather than duplicates.
int notificationId(String reminderId) {
  var h = 0x811c9dc5;
  for (final c in reminderId.codeUnits) {
    h ^= c;
    // h * 0x01000193 (the FNV prime, 2^24 + 0x193) split so it stays exact on every platform
    h = (((h << 24) & 0xFFFFFFFF) + h * 0x193) & 0xFFFFFFFF;
  }
  return h & 0x7FFFFFFF;
}
