import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:printing/printing.dart';

import 'app_state.dart';
import 'auth.dart';
import 'common.dart';
import 'health_reports.dart';
import 'l10n.dart';
import 'repositories.dart';
import 'theme.dart';

/// Shows a report's PDF (tests replace it: the real preview needs the platform renderer).
typedef PdfViewBuilder = Widget Function(BuildContext context, Uint8List pdf);

/// Opens the system share sheet with the PDF (save to Files, send by email...). The file is
/// handed over directly: no link to it exists anywhere.
typedef PdfShare = Future<void> Function(Uint8List pdf, String filename);

Widget _defaultView(BuildContext context, Uint8List pdf) => PdfPreview(
  build: (_) async => pdf,
  useActions: false,
  canChangeOrientation: false,
  canChangePageFormat: false,
  canDebug: false,
  allowPrinting: false,
  allowSharing: false,
  pdfFileName: 'health-report.pdf',
);

Future<void> _defaultShare(Uint8List pdf, String filename) =>
    Printing.sharePdf(bytes: pdf, filename: filename);

String reportPeriod(BuildContext context, HealthReport r) {
  final loc = MaterialLocalizations.of(context);
  final from = r.firstDay.year == r.lastDay.year
      ? loc.formatShortMonthDay(r.firstDay)
      : loc.formatShortDate(r.firstDay);
  return context.tr('report_period', {
    'from': from,
    'to': '${loc.formatShortMonthDay(r.lastDay)} ${r.lastDay.year}',
  });
}

/// The language of the PDF to ask for: the app's language (the backend stores both).
String reportLanguage(BuildContext context) =>
    Localizations.localeOf(context).languageCode == 'ar' ? 'ar' : 'en';

/// The patient's automatic 14-day health reports. They are sent automatically to the doctor the
/// patient is linked to (the link code is the only authorization); the patient always keeps them,
/// with or without a linked doctor.
class HealthReportsScreen extends StatefulWidget {
  const HealthReportsScreen({
    super.key,
    this.api,
    this.viewBuilder,
    this.share,
  });

  /// The backend; tests pass a fake. Default: [HealthReportsService] with the patient's token.
  final HealthReportsApi? api;
  final PdfViewBuilder? viewBuilder;
  final PdfShare? share;

  @override
  State<HealthReportsScreen> createState() => _HealthReportsScreenState();
}

class _HealthReportsScreenState extends State<HealthReportsScreen> {
  /// The backend: the given one, the one in [Repositories] (tests), or the real client
  /// (made here and closed with the screen).
  late final HealthReportsApi _api;
  HealthReportsService? _owned;

  List<HealthReport>? _reports;
  Object? _error;

  @override
  void initState() {
    super.initState();
    final given = widget.api ?? context.repos.healthReports;
    _api =
        given ??
        (_owned = HealthReportsService(
          idToken: AppScope.read<AuthSession>(context).idToken,
        ));
    _load();
  }

  @override
  void dispose() {
    _owned?.close();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() => _error = null);
    try {
      final r = await _api.reports();
      if (mounted) setState(() => _reports = r);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  void _open(HealthReport r) => Navigator.of(context).push(
    MaterialPageRoute(
      builder: (_) => ReportViewerScreen(
        report: r,
        api: _api,
        viewBuilder: widget.viewBuilder,
        share: widget.share,
      ),
    ),
  );

  @override
  Widget build(BuildContext context) => SubPage(
    title: context.tr('reports_title'),
    onRefresh: _load,
    children: [
      Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(
            Icons.verified_user_outlined,
            size: 20,
            color: context.palette.primary,
          ),
          const SizedBox(width: Gap.sm),
          Expanded(
            child: Text(
              context.tr('reports_intro'),
              key: const ValueKey('reports-intro'),
              style: context.text.bodyMedium!.copyWith(
                color: context.palette.ink,
              ),
            ),
          ),
        ],
      ),
      const SizedBox(height: Gap.lg),
      ..._list(),
    ],
  );

  List<Widget> _list() {
    final reports = _reports;
    if (_error != null && reports == null) {
      return [ErrorState(message: errorText(context, _error!), onRetry: _load)];
    }
    if (reports == null) return const [LoadingState()];
    if (reports.isEmpty) {
      return [
        EmptyState(
          icon: Icons.description_outlined,
          title: context.tr('reports_empty'),
          message: context.tr('reports_empty_body'),
        ),
      ];
    }
    return [for (final r in reports) _ReportCard(r, onOpen: () => _open(r))];
  }
}

class _ReportCard extends StatelessWidget {
  const _ReportCard(this.report, {required this.onOpen});
  final HealthReport report;
  final VoidCallback onOpen;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final r = report;
    final (status, color) = r.sentToDoctor
        ? (context.tr('report_sent'), p.normal)
        : (context.tr('report_available'), p.primary);
    return AppCard(
      key: ValueKey('report-${r.id}'),
      margin: const EdgeInsets.only(bottom: Gap.md),
      padding: const EdgeInsets.all(Gap.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const IconCircle(Icons.description_rounded, size: 44),
              const SizedBox(width: Gap.md),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      reportPeriod(context, r),
                      style: context.text.titleMedium,
                    ),
                    if (r.generatedAt != null)
                      GluedText(
                        context.tr('report_created', {
                          'time': dateTimeLabel(context, r.generatedAt!),
                        }),
                        style: context.text.bodyMedium,
                      ),
                    const SizedBox(height: Gap.xs),
                    Wrap(
                      spacing: Gap.xs,
                      runSpacing: Gap.xs,
                      children: [
                        StatusPill(status, color),
                        if (r.test)
                          StatusPill(context.tr('report_test'), p.caution),
                      ],
                    ),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: Gap.md),
          Align(
            alignment: AlignmentDirectional.centerEnd,
            child: FilledButton.tonalIcon(
              key: ValueKey('open-${r.id}'),
              onPressed: onOpen,
              icon: const Icon(Icons.picture_as_pdf_outlined),
              label: Text(context.tr('report_open')),
            ),
          ),
        ],
      ),
    );
  }
}

/// One report's PDF, loaded through the authenticated backend each time it is opened (kept in
/// memory only), with Share / Save through the system share sheet.
class ReportViewerScreen extends StatefulWidget {
  const ReportViewerScreen({
    super.key,
    required this.report,
    required this.api,
    this.viewBuilder,
    this.share,
  });
  final HealthReport report;
  final HealthReportsApi api;
  final PdfViewBuilder? viewBuilder;
  final PdfShare? share;

  @override
  State<ReportViewerScreen> createState() => _ReportViewerScreenState();
}

class _ReportViewerScreenState extends State<ReportViewerScreen> {
  Uint8List? _pdf;
  Object? _error;
  String? _lang; // the app's language, read once the widget is in the tree

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_lang == null) {
      _lang = reportLanguage(context);
      _load();
    }
  }

  Future<void> _load() async {
    setState(() {
      _error = null;
      _pdf = null;
    });
    try {
      final pdf = await widget.api.pdf(
        widget.report.id,
        lang: _lang ?? 'en',
      );
      if (mounted) setState(() => _pdf = pdf);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  String get _filename {
    String d(DateTime t) =>
        '${t.year}-${t.month.toString().padLeft(2, '0')}-${t.day.toString().padLeft(2, '0')}';
    final kind = widget.report.test ? 'test-report' : 'health-report';
    return '$kind-${d(widget.report.firstDay)}-${d(widget.report.lastDay)}.pdf';
  }

  Future<void> _share() async {
    final pdf = _pdf;
    if (pdf == null) return;
    try {
      await (widget.share ?? _defaultShare)(pdf, _filename);
    } catch (e) {
      if (mounted) showSnack(context, context.tr('error_generic'));
    }
  }

  @override
  Widget build(BuildContext context) {
    final pdf = _pdf;
    return Scaffold(
      appBar: pageBar(
        context,
        reportPeriod(context, widget.report),
        actions: [
          IconButton(
            key: const ValueKey('report-share'),
            tooltip: context.tr('report_share'),
            onPressed: pdf == null ? null : _share,
            icon: const Icon(Icons.ios_share_rounded),
          ),
        ],
      ),
      body: SafeArea(
        child: _error != null
            ? Center(
                child: ErrorState(
                  message: errorText(context, _error!),
                  onRetry: _load,
                ),
              )
            : pdf == null
            ? Center(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const CircularProgressIndicator(),
                    const SizedBox(height: Gap.md),
                    Text(
                      context.tr('report_loading'),
                      style: context.text.bodyMedium,
                    ),
                  ],
                ),
              )
            : (widget.viewBuilder ?? _defaultView)(context, pdf),
      ),
    );
  }
}
