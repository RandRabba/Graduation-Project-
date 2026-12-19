import 'dart:async';
import 'package:flutter/material.dart';
import 'common.dart';
import 'doctor_connection.dart';
import 'l10n.dart';
import 'models.dart';
import 'repositories.dart';
import 'theme.dart';

/// True while the chat with the doctor is on screen (the app is in front and the conversation is shown): a push
/// notification about a new message then shows nothing, the conversation updates by itself (push.dart).
final doctorChatOnScreen = ValueNotifier<bool>(false);

/// Messages with the clinic's doctor. A paid feature: shows the offer until it's unlocked.
class DoctorChatScreen extends StatefulWidget {
  const DoctorChatScreen({super.key});

  @override
  State<DoctorChatScreen> createState() => _DoctorChatScreenState();
}

class _DoctorChatScreenState extends State<DoctorChatScreen> {
  Person? _doctor;
  bool _access = false, _loading = true, _buying = false;
  Object? _error;

  @override
  void initState() {
    super.initState();
    _open();
  }

  Future<void> _open() async {
    final repos = context.repos;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final doctor = await repos.doctorChat.doctor();
      final access = await repos.entitlements.hasAccess(PaidFeature.doctorChat);
      if (mounted) {
        setState(() {
          _doctor = doctor;
          _access = access;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _buy({bool restore = false}) async {
    final entitlements = context.repos.entitlements;
    setState(() => _buying = true);
    try {
      final bool access;
      if (restore) {
        await entitlements.restore();
        access = await entitlements.hasAccess(PaidFeature.doctorChat);
      } else {
        access = await entitlements.purchase(PaidFeature.doctorChat);
      }
      if (!mounted) return;
      setState(() => _access = access);
      if (!access && restore) {
        showSnack(context, context.tr('nothing_to_restore'));
      }
    } catch (e) {
      if (mounted) showSnack(context, errorText(context, e));
    } finally {
      if (mounted) setState(() => _buying = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final doctor = _doctor;
    if (doctor != null && _access) {
      return _ChatView(
        doctor: doctor,
        onLocked: () => setState(() => _access = false),
      );
    }
    return SubPage(
      title: context.tr('chat_doctor'),
      children: [
        if (_loading)
          const LoadingState()
        else if (doctor == null)
          ErrorState(message: errorText(context, _error!), onRetry: _open)
        else ...[
          EmptyState(
            icon: Icons.workspace_premium_rounded,
            title: context.tr('chat_paid_title'),
            message: context.tr('chat_paid_body', {'name': doctor.fullName}),
          ),
          SettingsGroup(context.tr('your_doctor'), [
            SettingsTile(
              Icons.medical_services_rounded,
              doctor.fullName,
              value: doctor.specialty,
            ),
          ]),
          PrimaryButton(
            context.tr(_buying ? 'loading' : 'unlock_chat'),
            icon: Icons.lock_open_rounded,
            onPressed: _buying ? null : _buy,
          ),
          TextButton(
            onPressed: _buying ? null : () => _buy(restore: true),
            child: Text(context.tr('restore_purchase')),
          ),
        ],
      ],
    );
  }
}

class _ChatView extends StatefulWidget {
  const _ChatView({required this.doctor, required this.onLocked});
  final Person doctor;

  /// Called when access to the paid chat is gone (e.g. the subscription ended).
  final VoidCallback onLocked;

  @override
  State<_ChatView> createState() => _ChatViewState();
}

/// The conversation, live: one real-time listener on it ([DoctorChatRepository.watch]) while
/// the screen is open, no polling. A doctor's message shows as soon as it is stored. The
/// patient's own message shows at once ("Sending…"), under the id it is saved with, so the
/// listener's copy replaces it instead of adding a second one; it shows "Not sent" with Retry
/// when saving fails, and Retry saves it under the same id. After a break in the connection,
/// Firestore reconnects by itself and the listener brings what was missed.
class _ChatViewState extends State<_ChatView> with WidgetsBindingObserver {
  static const _window = 50;

  final _ctrl = TextEditingController();
  final _scroll = ScrollController();

  // Every message shown, by id: the listener's newest ones, earlier ones loaded on demand, and
  // the patient's own still being saved. Messages are never deleted, so none is removed.
  final _byId = <String, ChatMessage>{};
  // The patient's messages that could not be saved (shown with Retry).
  final _failed = <String>{};

  StreamSubscription<List<ChatMessage>>? _sub;
  bool _loading = true, _older = false, _hasMore = false, _olderLoaded = false;
  bool _foreground = true, _unreadWhileAway = false;
  Object? _error;

  /// The patient unlinked from this doctor: the old messages stay readable, nothing can be sent
  /// (the Firestore rules refuse a message without the link).
  bool _unlinked = false;

  DoctorChatRepository get _chat => context.repos.doctorChat;

  /// Oldest first by the server's time; messages still being saved last, in the order sent.
  List<ChatMessage> get _messages {
    final all = _byId.values.toList();
    all.sort((a, b) {
      if (a.pending != b.pending) return a.pending ? 1 : -1;
      final c = a.at.compareTo(b.at);
      return c != 0 ? c : a.id.compareTo(b.id);
    });
    return all;
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    doctorChatOnScreen.value = true;
    _listen();
    _readConnection();
  }

  /// Whether the patient unlinked from this doctor (the conversation's `unlinkedAt`). When it
  /// cannot be read the input stays as it was; the rules still refuse a message without a link.
  Future<void> _readConnection() async {
    final api = context.repos.doctorConnection ?? FirestoreDoctorConnection();
    try {
      final connection = await api.current();
      if (mounted) {
        setState(() => _unlinked = connection == DoctorConnection.unlinked);
      }
    } catch (_) {
      // keep the input as it is
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    doctorChatOnScreen.value = false;
    _sub?.cancel();
    _ctrl.dispose();
    _scroll.dispose();
    super.dispose();
  }

  // A doctor's message counts as read only while the chat is on screen.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _foreground = state == AppLifecycleState.resumed;
    doctorChatOnScreen.value = _foreground;
    if (_foreground && _unreadWhileAway) {
      _unreadWhileAway = false;
      _markRead();
    }
  }

  void _listen() {
    _sub?.cancel();
    setState(() {
      _loading = true;
      _error = null;
    });
    var first = true;
    _sub = _chat
        .watch(limit: _window)
        .listen(
          (list) {
            if (!mounted) return;
            var added = false, fromDoctor = false;
            setState(() {
              for (final m in list) {
                final old = _byId[m.id];
                if (old == null) {
                  added = true;
                  if (!m.fromPatient) fromDoctor = true;
                }
                // a message being saved keeps the patient's copy until the server's time is known
                if (old == null || !m.pending) _byId[m.id] = m;
                if (!m.pending) _failed.remove(m.id);
              }
              if (!_olderLoaded) _hasMore = list.length >= _window;
              _loading = false;
            });
            if (first || fromDoctor) {
              if (_foreground) {
                _markRead();
              } else {
                _unreadWhileAway = true;
              }
            }
            if (first || added) _toEnd();
            first = false;
          },
          onError: (Object e) {
            if (!mounted) return;
            if (e is PaymentRequired) {
              widget.onLocked();
              return;
            }
            setState(() {
              _error = e;
              _loading = false;
            });
          },
        );
  }

  Future<void> _loadOlder() async {
    final confirmed = _messages.where((m) => !m.pending);
    if (_older || confirmed.isEmpty) return;
    setState(() => _older = true);
    try {
      final page = await _chat.history(limit: 50, before: confirmed.first.at);
      if (!mounted) return;
      setState(() {
        for (final m in page.items) {
          _byId.putIfAbsent(m.id, () => m);
        }
        _hasMore = page.nextBefore != null;
        _olderLoaded = true;
      });
    } catch (e) {
      if (mounted) showSnack(context, errorText(context, e));
    } finally {
      if (mounted) setState(() => _older = false);
    }
  }

  void _markRead() => _chat.markRead().catchError((_) {});

  void _send() {
    final text = _ctrl.text.trim();
    if (text.isEmpty) return;
    _ctrl.clear();
    final id = _chat.newMessageId(), now = DateTime.now();
    setState(
      () => _byId[id] = ChatMessage(
        id: id,
        senderRole: 'patient',
        text: text,
        at: now,
        createdAt: utcIso(now),
        pending: true,
      ),
    );
    _toEnd();
    _deliver(id);
  }

  Future<void> _deliver(String id) async {
    final m = _byId[id];
    if (m == null) return;
    setState(() => _failed.remove(id));
    try {
      await _chat.send(id, m.text);
    } on PaymentRequired {
      if (mounted) widget.onLocked();
    } catch (_) {
      if (mounted && (_byId[id]?.pending ?? false)) {
        setState(() => _failed.add(id));
      }
    }
  }

  void _toEnd() => WidgetsBinding.instance.addPostFrameCallback((_) {
    if (_scroll.hasClients) {
      _scroll.animateTo(
        _scroll.position.maxScrollExtent,
        duration: const Duration(milliseconds: 250),
        curve: Curves.easeOut,
      );
    }
  });

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Scaffold(
      appBar: AppBar(
        titleSpacing: 0,
        title: Row(
          children: [
            Container(
              width: 40,
              height: 40,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                gradient: p.hero,
              ),
              child: const Icon(
                Icons.medical_services_rounded,
                color: Colors.white,
                size: 20,
              ),
            ),
            const SizedBox(width: Gap.md),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    widget.doctor.fullName,
                    style: context.text.titleMedium,
                    overflow: TextOverflow.ellipsis,
                  ),
                  Text(
                    widget.doctor.specialty ?? context.tr('your_doctor'),
                    style: context.text.labelSmall,
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
      body: SafeArea(
        child: Column(
          children: [
            Expanded(child: _body()),
            _composer(),
          ],
        ),
      ),
    );
  }

  Widget _body() {
    if (_loading) return const LoadingState();
    if (_error != null) {
      return ListView(
        children: [
          ErrorState(message: errorText(context, _error!), onRetry: _listen),
        ],
      );
    }
    final messages = _messages;
    if (messages.isEmpty) {
      return ListView(
        children: [
          EmptyState(
            icon: Icons.forum_outlined,
            title: context.tr('chat_empty'),
            message: context.tr('chat_empty_body', {
              'name': widget.doctor.fullName,
            }),
          ),
          const Padding(
            padding: EdgeInsets.symmetric(horizontal: Gap.page),
            child: _UrgentNote(),
          ),
        ],
      );
    }
    return ListView(
      controller: _scroll,
      padding: const EdgeInsets.fromLTRB(Gap.page, Gap.sm, Gap.page, Gap.lg),
      children: [
        const _UrgentNote(),
        if (_hasMore)
          Center(
            child: TextButton.icon(
              onPressed: _older ? null : _loadOlder,
              icon: const Icon(Icons.history_rounded, size: 18),
              label: Text(context.tr(_older ? 'loading' : 'load_earlier')),
            ),
          ),
        for (final m in messages)
          _MessageBubble(
            key: ValueKey('msg-${m.id}'),
            text: m.text,
            mine: m.fromPatient,
            time: _failed.contains(m.id)
                ? context.tr('not_sent')
                : m.pending
                ? context.tr('sending')
                : dateTimeLabel(context, m.at),
            failed: _failed.contains(m.id),
            onRetry: () => _deliver(m.id),
          ),
      ],
    );
  }

  Widget _composer() {
    if (!_unlinked) return _inputBar();
    final p = context.palette;
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Padding(
          key: const ValueKey('chat-unlinked-note'),
          padding: const EdgeInsets.fromLTRB(Gap.lg, Gap.sm, Gap.lg, 0),
          child: Row(
            children: [
              Icon(Icons.link_off_rounded, size: 20, color: p.muted),
              const SizedBox(width: Gap.sm),
              Expanded(
                child: Text(
                  context.tr('chat_unlinked_note'),
                  style: context.text.bodyMedium,
                ),
              ),
            ],
          ),
        ),
        _inputBar(),
      ],
    );
  }

  Widget _inputBar() {
    final p = context.palette;
    return Padding(
      padding: const EdgeInsets.fromLTRB(Gap.lg, Gap.sm, Gap.lg, Gap.md),
      child: Container(
        padding: const EdgeInsetsDirectional.fromSTEB(
          Gap.lg + 2,
          Gap.xs,
          Gap.xs + 2,
          Gap.xs,
        ),
        decoration: BoxDecoration(
          color: p.surface,
          borderRadius: BorderRadius.circular(Radii.xl),
          border: Border.all(color: p.border),
          boxShadow: [
            BoxShadow(
              color: p.shadow,
              blurRadius: 16,
              offset: const Offset(0, 4),
            ),
          ],
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.end,
          children: [
            Expanded(
              child: TextField(
                controller: _ctrl,
                minLines: 1,
                maxLines: 4,
                maxLength: 2000,
                enabled: !_loading && _error == null && !_unlinked,
                textCapitalization: TextCapitalization.sentences,
                style: context.text.bodyLarge,
                decoration: InputDecoration(
                  hintText: context.tr('message_doctor_hint'),
                  filled: false,
                  counterText: '',
                  border: InputBorder.none,
                  focusedBorder: InputBorder.none,
                  contentPadding: const EdgeInsets.symmetric(vertical: 14),
                ),
              ),
            ),
            const SizedBox(width: Gap.sm),
            ValueListenableBuilder<TextEditingValue>(
              valueListenable: _ctrl,
              builder: (context, v, _) => IconButton.filled(
                tooltip: context.tr('ai_send'),
                onPressed: _unlinked || v.text.trim().isEmpty ? null : _send,
                style: IconButton.styleFrom(
                  backgroundColor: p.primary,
                  foregroundColor: p.onPrimary,
                  disabledBackgroundColor: p.border,
                  minimumSize: const Size(48, 48),
                ),
                icon: const Icon(Icons.arrow_upward_rounded),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Messages aren't monitored around the clock, so emergencies need another route.
class _UrgentNote extends StatelessWidget {
  const _UrgentNote();

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Container(
      margin: const EdgeInsets.only(bottom: Gap.sm),
      padding: const EdgeInsets.all(Gap.md),
      decoration: BoxDecoration(
        color: p.surfaceAlt,
        borderRadius: BorderRadius.circular(Radii.md),
        border: Border.all(color: p.border),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(Icons.health_and_safety_outlined, size: 20, color: p.primary),
          const SizedBox(width: Gap.sm + 2),
          Expanded(
            child: Text(
              context.tr('chat_urgent_note'),
              style: context.text.bodyMedium!.copyWith(fontSize: 13),
            ),
          ),
        ],
      ),
    );
  }
}

class _MessageBubble extends StatelessWidget {
  const _MessageBubble({
    super.key,
    required this.text,
    required this.mine,
    required this.time,
    this.failed = false,
    this.onRetry,
  });
  final String text, time;
  final bool mine, failed;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    const r = Radius.circular(Radii.lg - 2);
    const tail = Radius.circular(6);
    final fg = mine ? p.onPrimary : p.ink;
    return Align(
      alignment: mine
          ? AlignmentDirectional.centerEnd
          : AlignmentDirectional.centerStart,
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: 5),
        padding: const EdgeInsets.symmetric(
          horizontal: Gap.lg,
          vertical: Gap.md - 2,
        ),
        constraints: BoxConstraints(
          maxWidth: MediaQuery.sizeOf(context).width * .76,
        ),
        decoration: BoxDecoration(
          color: failed
              ? p.critical.withAlpha(20)
              : (mine ? p.primary : p.surface),
          border: mine && !failed
              ? null
              : Border.all(color: failed ? p.critical.withAlpha(90) : p.border),
          borderRadius: BorderRadiusDirectional.only(
            topStart: r,
            topEnd: r,
            bottomStart: mine ? r : tail,
            bottomEnd: mine ? tail : r,
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            if (!mine)
              Text(
                context.tr('doctor'),
                style: context.text.labelSmall!.copyWith(
                  color: p.primary,
                  fontWeight: FontWeight.w700,
                ),
              ),
            Text(
              text,
              style: TextStyle(
                fontSize: 16,
                height: 1.45,
                color: failed ? p.ink : fg,
              ),
            ),
            const SizedBox(height: 2),
            Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                if (failed) ...[
                  Icon(
                    Icons.error_outline_rounded,
                    size: 14,
                    color: p.critical,
                  ),
                  const SizedBox(width: 4),
                ],
                // can shrink (a short message with "Not sent" and Retry, large text)
                Flexible(
                  child: Text(
                    time,
                    style: TextStyle(
                      fontSize: 11.5,
                      color: failed ? p.critical : fg.withAlpha(190),
                    ),
                  ),
                ),
                if (failed)
                  TextButton(
                    onPressed: onRetry,
                    style: TextButton.styleFrom(
                      minimumSize: const Size(48, 32),
                      padding: const EdgeInsets.symmetric(horizontal: Gap.sm),
                    ),
                    child: Text(context.tr('retry')),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
