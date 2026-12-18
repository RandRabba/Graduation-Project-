// The patient's reminders as the caregiver sees them: type, repeat, status and
// order, built from what the patient app stores.
import 'package:flutter_test/flutter_test.dart';

import 'package:caregiver_app/caregiver/l10n/app_strings.dart';
import 'package:caregiver_app/caregiver/models/models.dart';
import 'package:caregiver_app/caregiver/services/reminder_math.dart';
import 'package:caregiver_app/caregiver/utils/formatters.dart';

ReminderInput _in(
  String title,
  DateTime dueAt, {
  String category = 'glucose',
  String repeat = 'none',
  bool enabled = true,
  bool completed = false,
}) => ReminderInput(
  title: title,
  category: category,
  dueAt: dueAt,
  repeat: repeat,
  enabled: enabled,
  completed: completed,
);

void main() {
  // Friday 18 Dec 2026, 15:00
  final DateTime now = DateTime(2026, 12, 18, 15);

  group('category and repeat', () {
    test(
      'every category of the patient app has a type; anything else is general',
      () {
        expect(reminderTypeFor('glucose'), ReminderType.glucose);
        expect(reminderTypeFor('meal'), ReminderType.meal);
        expect(reminderTypeFor('appointment'), ReminderType.appointment);
        expect(reminderTypeFor('general'), ReminderType.general);
        expect(reminderTypeFor('something new'), ReminderType.general);
        expect(reminderTypeFor(null), ReminderType.general);
      },
    );

    test('none, daily and weekly; anything else is a one-time reminder', () {
      expect(reminderRepeatFor('none'), ReminderRepeat.once);
      expect(reminderRepeatFor('daily'), ReminderRepeat.daily);
      expect(reminderRepeatFor('weekly'), ReminderRepeat.weekly);
      expect(reminderRepeatFor('monthly'), ReminderRepeat.once);
      expect(reminderRepeatFor(null), ReminderRepeat.once);
    });
  });

  group('nextFire', () {
    test('a time still ahead is itself, repeating or not', () {
      final DateTime due = DateTime(2026, 12, 20, 9);
      expect(nextFire(due, ReminderRepeat.once, now), due);
      expect(nextFire(due, ReminderRepeat.daily, now), due);
      expect(nextFire(due, ReminderRepeat.weekly, now), due);
    });

    test('a time that is exactly now has not passed', () {
      expect(nextFire(now, ReminderRepeat.once, now), now);
    });

    test('a one-time reminder that is past has no next time', () {
      expect(
        nextFire(DateTime(2026, 12, 18, 8), ReminderRepeat.once, now),
        isNull,
      );
      expect(
        nextFire(DateTime(2026, 11, 1, 8), ReminderRepeat.once, now),
        isNull,
      );
    });

    test(
      'a daily reminder rings today if its time is still ahead, tomorrow if not',
      () {
        expect(
          nextFire(DateTime(2026, 12, 1, 20), ReminderRepeat.daily, now),
          DateTime(2026, 12, 18, 20),
        );
        expect(
          nextFire(DateTime(2026, 12, 1, 8), ReminderRepeat.daily, now),
          DateTime(2026, 12, 19, 8),
        );
      },
    );

    test('a weekly reminder keeps its weekday', () {
      // first rang on Tuesday 1 Dec 2026; the next Tuesday is 22 Dec
      final DateTime? next = nextFire(
        DateTime(2026, 12, 1, 9),
        ReminderRepeat.weekly,
        now,
      );
      expect(next, DateTime(2026, 12, 22, 9));
      expect(next!.weekday, DateTime.tuesday);
      // first rang on Friday 11 Dec at 20:00: still today
      expect(
        nextFire(DateTime(2026, 12, 11, 20), ReminderRepeat.weekly, now),
        DateTime(2026, 12, 18, 20),
      );
      // first rang on Friday 11 Dec at 08:00: already past today, so next Friday
      expect(
        nextFire(DateTime(2026, 12, 11, 8), ReminderRepeat.weekly, now),
        DateTime(2026, 12, 25, 8),
      );
    });

    test('it works across a month and a year end', () {
      final DateTime newYear = DateTime(2027, 1, 2, 10);
      expect(
        nextFire(DateTime(2026, 12, 20, 9), ReminderRepeat.daily, newYear),
        DateTime(2027, 1, 3, 9),
      );
      expect(
        nextFire(DateTime(2026, 12, 20, 9), ReminderRepeat.weekly, newYear),
        DateTime(2027, 1, 3, 9),
      );
    });
  });

  group('buildReminders', () {
    test('nothing in, nothing out', () {
      expect(buildReminders(const <ReminderInput>[], now), isEmpty);
    });

    test('a one-time reminder ahead is upcoming, with its day and time', () {
      final Reminder r = buildReminders(<ReminderInput>[
        _in(
          'Doctor visit',
          DateTime(2026, 12, 21, 9, 5),
          category: 'appointment',
        ),
      ], now).single;
      expect(r.name.en, 'Doctor visit');
      expect(
        r.name.ar,
        'Doctor visit',
        reason: 'the patient typed it; it is shown as typed',
      );
      expect(r.type, ReminderType.appointment);
      expect(r.repeat, ReminderRepeat.once);
      expect(r.status, ReminderStatus.upcoming);
      expect(r.time, '09:05');
      expect(r.dueOn, DateTime(2026, 12, 21));
    });

    test('a one-time reminder that passed without being done is missed', () {
      final Reminder r = buildReminders(<ReminderInput>[
        _in('Check', DateTime(2026, 12, 18, 8)),
      ], now).single;
      expect(r.status, ReminderStatus.missed);
      expect(r.time, '08:00');
      expect(r.dueOn, DateTime(2026, 12, 18));
    });

    test('done and off win over the time', () {
      final List<Reminder> list = buildReminders(<ReminderInput>[
        _in('Done', DateTime(2026, 12, 18, 8), completed: true),
        _in('Off', DateTime(2026, 12, 18, 8), enabled: false),
        _in(
          'Done and off',
          DateTime(2026, 12, 25, 8),
          enabled: false,
          completed: true,
        ),
      ], now);
      final Map<String, ReminderStatus> byName = <String, ReminderStatus>{
        for (final Reminder r in list) r.name.en: r.status,
      };
      expect(byName['Done'], ReminderStatus.done);
      expect(byName['Off'], ReminderStatus.off);
      expect(
        byName['Done and off'],
        ReminderStatus.done,
        reason: 'done is shown first',
      );
    });

    test(
      'a daily reminder is never missed: it shows its next time, with no day',
      () {
        final Reminder r = buildReminders(<ReminderInput>[
          _in('Morning', DateTime(2026, 12, 1, 7, 30), repeat: 'daily'),
        ], now).single;
        expect(r.status, ReminderStatus.upcoming);
        expect(r.repeat, ReminderRepeat.daily);
        expect(r.time, '07:30');
        expect(r.dueOn, isNull);
      },
    );

    test('a weekly reminder shows the day of its next time', () {
      final Reminder r = buildReminders(<ReminderInput>[
        _in(
          'Weigh in',
          DateTime(2026, 12, 1, 9),
          repeat: 'weekly',
          category: 'general',
        ),
      ], now).single;
      expect(r.status, ReminderStatus.upcoming);
      expect(r.repeat, ReminderRepeat.weekly);
      expect(r.dueOn, DateTime(2026, 12, 22));
      expect(r.dueOn!.weekday, DateTime.tuesday);
    });

    test('upcoming first (soonest first), then missed, done and off', () {
      final List<Reminder> list = buildReminders(<ReminderInput>[
        _in('off', DateTime(2026, 12, 19, 7), enabled: false),
        _in('done', DateTime(2026, 12, 19, 7), completed: true),
        _in('missed', DateTime(2026, 12, 17, 7)),
        _in('later', DateTime(2026, 12, 20, 7)),
        _in('soon', DateTime(2026, 12, 18, 16)),
        _in('daily at 8', DateTime(2026, 12, 1, 8), repeat: 'daily'),
      ], now);
      expect(list.map((Reminder r) => r.name.en).toList(), <String>[
        'soon',
        'daily at 8',
        'later',
        'missed',
        'done',
        'off',
      ]);
    });

    test('two reminders at the same time keep a stable order', () {
      final List<Reminder> a = buildReminders(<ReminderInput>[
        _in('b', DateTime(2026, 12, 19, 7)),
        _in('a', DateTime(2026, 12, 19, 7)),
      ], now);
      final List<Reminder> b = buildReminders(<ReminderInput>[
        _in('a', DateTime(2026, 12, 19, 7)),
        _in('b', DateTime(2026, 12, 19, 7)),
      ], now);
      expect(a.map((Reminder r) => r.name.en).toList(), <String>['a', 'b']);
      expect(b.map((Reminder r) => r.name.en).toList(), <String>['a', 'b']);
    });

    test(
      'the status follows the clock: the same reminder is missed once its time passes',
      () {
        final ReminderInput one = _in('Check', DateTime(2026, 12, 18, 16));
        expect(
          buildReminders(<ReminderInput>[one], now).single.status,
          ReminderStatus.upcoming,
        );
        expect(
          buildReminders(<ReminderInput>[
            one,
          ], DateTime(2026, 12, 18, 16, 1)).single.status,
          ReminderStatus.missed,
        );
      },
    );
  });

  group('reminderRepeatText', () {
    const AppStrings en = AppStrings(false);
    const AppStrings ar = AppStrings(true);

    Reminder reminder(ReminderRepeat repeat, [DateTime? dueOn]) => Reminder(
      name: const LocalizedText('x', 'x'),
      type: ReminderType.general,
      time: '09:00',
      repeat: repeat,
      status: ReminderStatus.upcoming,
      dueOn: dueOn,
    );

    test(
      'a one-time reminder shows its day, or "One time" when it has none',
      () {
        expect(
          reminderRepeatText(
            reminder(ReminderRepeat.once, DateTime(2026, 12, 21)),
            en,
          ),
          'Dec 21',
        );
        expect(
          reminderRepeatText(
            reminder(ReminderRepeat.once, DateTime(2026, 12, 21)),
            ar,
          ),
          '21 ديسمبر',
        );
        expect(
          reminderRepeatText(reminder(ReminderRepeat.once), en),
          'One time',
        );
        expect(
          reminderRepeatText(reminder(ReminderRepeat.once), ar),
          'مرة واحدة',
        );
      },
    );

    test('a daily reminder says every day', () {
      expect(
        reminderRepeatText(reminder(ReminderRepeat.daily), en),
        'Every day',
      );
      expect(reminderRepeatText(reminder(ReminderRepeat.daily), ar), 'كل يوم');
    });

    test('a weekly reminder names its weekday, in both languages', () {
      // Monday 14 Dec 2026 to Sunday 20 Dec 2026
      const List<String> english = <String>[
        'Every Monday',
        'Every Tuesday',
        'Every Wednesday',
        'Every Thursday',
        'Every Friday',
        'Every Saturday',
        'Every Sunday',
      ];
      const List<String> arabic = <String>[
        'كل اثنين',
        'كل ثلاثاء',
        'كل أربعاء',
        'كل خميس',
        'كل جمعة',
        'كل سبت',
        'كل أحد',
      ];
      for (int i = 0; i < 7; i++) {
        final Reminder r = reminder(
          ReminderRepeat.weekly,
          DateTime(2026, 12, 14 + i),
        );
        expect(r.dueOn!.weekday, i + 1);
        expect(reminderRepeatText(r, en), english[i]);
        expect(reminderRepeatText(r, ar), arabic[i]);
      }
    });

    test('the demo\'s weekly reminder has no day and keeps "Every Sunday"', () {
      expect(
        reminderRepeatText(reminder(ReminderRepeat.weekly), en),
        'Every Sunday',
      );
      expect(reminderRepeatText(reminder(ReminderRepeat.weekly), ar), 'كل أحد');
    });
  });

  group('strings of the reminders, reports and empty states', () {
    final List<String> keys = <String>[
      for (final ReminderType t in ReminderType.values) 'rt_${t.name}',
      for (final ReminderStatus st in ReminderStatus.values) 'rs_${st.name}',
      'rpt_once',
      'rpt_daily',
      'rpt_weekly',
      for (int d = 1; d <= 7; d++) 'rpt_w$d',
      'remEmpty',
      'repEmpty',
      'insEmpty',
    ];

    test('every key is translated into English and Arabic', () {
      const AppStrings en = AppStrings(false);
      const AppStrings ar = AppStrings(true);
      for (final String k in keys) {
        // a missing key comes back as the key itself
        expect(en.t(k) == k, isFalse, reason: 'English $k');
        expect(ar.t(k) == k, isFalse, reason: 'Arabic $k');
        expect(
          en.t(k) == ar.t(k),
          isFalse,
          reason: 'the same text in both languages: $k',
        );
      }
    });
  });
}
