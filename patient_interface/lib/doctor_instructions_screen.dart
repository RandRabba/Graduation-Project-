import 'package:flutter/material.dart';
import 'common.dart';
import 'l10n.dart';
import 'models.dart';
import 'repositories.dart';
import 'theme.dart';

/// The medical instructions the doctor wrote for the patient, newest first. Read only.
class DoctorInstructionsScreen extends StatefulWidget {
  const DoctorInstructionsScreen({super.key});

  @override
  State<DoctorInstructionsScreen> createState() =>
      _DoctorInstructionsScreenState();
}

class _DoctorInstructionsScreenState extends State<DoctorInstructionsScreen> {
  List<DoctorInstruction> _items = const [];
  bool _loading = true;
  Object? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final repo = context.repos.instructions;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final items = await repo.list();
      if (mounted) setState(() => _items = items);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return SubPage(
      title: context.tr('instructions_title'),
      onRefresh: _load,
      children: [
        if (_loading)
          const LoadingState()
        else if (_error != null)
          ErrorState(message: errorText(context, _error!), onRetry: _load)
        else if (_items.isEmpty)
          EmptyState(
            icon: Icons.assignment_outlined,
            title: context.tr('instructions_empty'),
            message: context.tr('instructions_empty_body'),
          )
        else
          for (final i in _items)
            AppCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(i.text, style: context.text.bodyLarge),
                  const SizedBox(height: Gap.sm),
                  Text(
                    dateTimeLabel(context, i.at),
                    style: context.text.bodySmall?.copyWith(color: p.muted),
                  ),
                ],
              ),
            ),
      ],
    );
  }
}
