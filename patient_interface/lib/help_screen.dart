import 'dart:math' as math;

import 'package:flutter/material.dart';

import 'common.dart';
import 'l10n.dart';
import 'theme.dart';

/// Profile > Help & support: how to use the app. Fixed text only, nothing is loaded or saved.
class HelpScreen extends StatelessWidget {
  const HelpScreen({super.key});

  @override
  Widget build(BuildContext context) => SubPage(
    title: context.tr('help'),
    children: [
      // first, so it is seen without scrolling
      _HelpCard(
        Icons.health_and_safety_outlined,
        'help_emergency_title',
        color: context.palette.caution,
        intro: 'help_emergency_body',
      ),
      const _HelpCard(
        Icons.lightbulb_outline_rounded,
        'help_start_title',
        intro: 'help_start_body',
        points: [
          'help_start_sensor',
          'help_start_summary',
          'help_start_meals',
          'help_start_profile',
        ],
      ),
      const _HelpCard(
        Icons.water_drop_outlined,
        'help_reading_title',
        numbered: true,
        points: ['help_reading_1', 'help_reading_2', 'help_reading_3'],
        notes: ['help_reading_earlier'],
      ),
      const _HelpCard(
        Icons.alarm_rounded,
        'help_reminders_title',
        numbered: true,
        points: ['help_reminders_1', 'help_reminders_2', 'help_reminders_3'],
        notes: ['help_reminders_delete', 'help_notifications'],
      ),
      const _HelpCard(
        Icons.medical_services_outlined,
        'help_doctor_title',
        numbered: true,
        points: ['help_doctor_1', 'help_doctor_2', 'help_doctor_3'],
        notes: ['help_doctor_linked', 'help_doctor_chat'],
      ),
      const _HelpCard(
        Icons.info_outline_rounded,
        'help_about_title',
        intro: 'help_about_body',
      ),
    ],
  );
}

/// One topic: an icon and a title, then its texts (all given as string keys).
class _HelpCard extends StatelessWidget {
  const _HelpCard(
    this.icon,
    this.title, {
    this.color,
    this.intro,
    this.points = const [],
    this.numbered = false,
    this.notes = const [],
  });
  final IconData icon;
  final String title;
  final Color? color;
  final String? intro;

  /// Steps in order when [numbered], else a bulleted list.
  final List<String> points;
  final bool numbered;
  final List<String> notes;

  @override
  Widget build(BuildContext context) {
    final style = context.text.bodyLarge;
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _header(context),
          if (intro != null) ...[
            const SizedBox(height: Gap.md),
            Text(context.tr(intro!), style: style),
          ],
          if (points.isNotEmpty) ...[
            const SizedBox(height: Gap.md),
            _points(context),
          ],
          for (final note in notes) ...[
            const SizedBox(height: Gap.md),
            Text(context.tr(note), style: style),
          ],
        ],
      ),
    );
  }

  /// The title goes under the icon when a word would not fit beside it.
  Widget _header(BuildContext context) => LayoutBuilder(
    builder: (context, box) {
      const size = 42.0;
      final style = context.text.titleMedium;
      final circle = IconCircle(icon, color: color, size: size);
      final text = Semantics(
        header: true,
        child: Text(context.tr(title), style: style),
      );
      return wordsFit(context, box.maxWidth - size - Gap.md, [
            (context.tr(title), style),
          ])
          ? Row(
              children: [
                circle,
                const SizedBox(width: Gap.md),
                Expanded(child: text),
              ],
            )
          : Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                circle,
                const SizedBox(height: Gap.sm),
                text,
              ],
            );
    },
  );

  /// Each text goes beside its number or bullet, or all of them under it when a word would not fit.
  Widget _points(BuildContext context) => LayoutBuilder(
    builder: (context, box) {
      final style = context.text.bodyLarge;
      final texts = [for (final key in points) context.tr(key)];
      final marks = [
        for (var i = 1; i <= texts.length; i++) numbered ? '$i.' : '•',
      ];
      final markWidth = [
        for (final m in marks) textRoom(context, m, style).line,
      ].reduce(math.max);
      final beside = wordsFit(context, box.maxWidth - markWidth - Gap.sm, [
        for (final t in texts) (t, style),
      ]);
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final (i, text) in texts.indexed) ...[
            if (i > 0) const SizedBox(height: Gap.sm),
            // read out as one item
            MergeSemantics(
              child: beside
                  ? Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        SizedBox(
                          width: markWidth,
                          child: Text(marks[i], style: style),
                        ),
                        const SizedBox(width: Gap.sm),
                        Expanded(child: Text(text, style: style)),
                      ],
                    )
                  : Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(marks[i], style: style),
                        Text(text, style: style),
                      ],
                    ),
            ),
          ],
        ],
      );
    },
  );
}
