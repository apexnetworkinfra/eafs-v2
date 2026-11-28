import 'dart:async';

import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

import '../services/offline_queue.dart';
import '../services/punch_service.dart';
import 'expenses_page.dart';

/// Employee home (approved design "round Punch In"): shift + live clock, the big round
/// punch button (In → Out → Day completed), today's status and this week at a glance.
class HomePage extends StatefulWidget {
  const HomePage({super.key, required this.session, required this.openReports, required this.openAttendance,
    required this.openLeave, required this.openProfile, required this.openDocuments});
  final EafsSession session;
  final VoidCallback openReports;
  final VoidCallback openAttendance;
  final VoidCallback openLeave;
  final VoidCallback openProfile;
  final VoidCallback openDocuments;

  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> with WidgetsBindingObserver {
  late final PunchService _punch = PunchService(widget.session.api);
  late final OfflinePunchQueue _queue = OfflinePunchQueue(widget.session.api);
  List<PendingPunch> _pending = const [];
  int _ticks = 0;
  int _feedTick = 0;
  Map<String, dynamic>? _today;
  List<Map<String, dynamic>> _history = const [];
  Object? _error;
  bool _busy = false;
  String _step = '';
  Timer? _clock;
  Map<String, dynamic>? _leave;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _syncPending();
    GwPush.start(widget.session, app: 'EMPLOYEE');
    GwPush.received.addListener(_onPush);
    leaveChanged.addListener(_loadLeave);
    _loadLeave();
    _clock = Timer.periodic(const Duration(seconds: 1), (_) {
      if (!mounted) return;
      setState(() {});
      if (++_ticks % 60 == 0 && _pending.any((p) => p.error == null)) _syncPending();
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    GwPush.received.removeListener(_onPush);
    leaveChanged.removeListener(_loadLeave);
    _clock?.cancel();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _syncPending();
  }

  Future<void> _loadLeave() async {
    try {
      final b = Map<String, dynamic>.from(await widget.session.api.get('/api/v1/leave/me/balance') as Map);
      if (mounted) setState(() => _leave = b);
    } catch (_) {
      // The card shows a dash until the next try.
    }
  }

  Future<void> _applyLeave() async {
    final sent = await showApplyLeaveSheet(context, widget.session.api);
    if (sent == true && mounted) showMessage(context, 'Leave request sent to HR');
  }

  void _onPush() {
    if (mounted) setState(() => _feedTick++);
  }

  /// Sends punches saved offline (if any), then reloads today's status.
  Future<void> _syncPending() async {
    final sent = await _queue.sync();
    final left = await _queue.items();
    if (mounted) setState(() => _pending = left);
    if (sent > 0 && mounted) showMessage(context, sent == 1 ? 'Offline punch sent.' : '$sent offline punches sent.');
    await _load();
  }

  PendingPunch? get _pendingIn {
    final ins = _pending.where((p) => p.kind == 'IN' && p.error == null);
    return ins.isEmpty ? null : ins.last;
  }

  bool get _pendingOut => _pending.any((p) => p.kind == 'OUT' && p.error == null);

  /// Server state, overridden by punches still waiting on the phone.
  String get _state {
    if (_pendingOut) return 'COMPLETED';
    if (_pendingIn != null) return 'OPEN';
    return '${_today?['state'] ?? 'NOT_PUNCHED_IN'}';
  }
  bool get _locationOff => _today?['location_rule'] == 'OFF';
  Map<String, dynamic>? get _open =>
      _today?['attendance'] == null ? null : Map<String, dynamic>.from(_today!['attendance'] as Map);
  Map<String, dynamic>? get _record =>
      _open ?? (_today?['today'] == null ? null : Map<String, dynamic>.from(_today!['today'] as Map));

  Future<void> _load() async {
    try {
      final api = widget.session.api;
      final data = await api.get('/api/v1/attendance/me/current');
      List<Map<String, dynamic>> history = const [];
      try {
        final rows = await api.get('/api/v1/attendance/me/history', query: {'limit': '40'}) as List;
        history = rows.map((e) => Map<String, dynamic>.from(e as Map)).toList();
      } catch (_) {
        // The week strip is optional.
      }
      if (mounted) {
        setState(() {
          _today = Map<String, dynamic>.from(data as Map);
          _history = history;
          _error = null;
        });
      }
    } on EafsApiException catch (e) {
      if (e.statusCode == 401) return widget.session.expired();
      if (mounted) setState(() => _error = e);
    }
  }

  Future<void> _punchIn() async {
    setState(() {
      _busy = true;
      _step = 'Opening camera…';
    });
    try {
      final selfie = await _punch.takeSelfie();
      if (selfie == null) return;
      Map<String, dynamic>? location;
      String? place;
      if (!_locationOff) {
        setState(() => _step = 'Checking location…');
        location = await _punch.currentLocation();
        place = await _punch.placeName(location);
      }
      setState(() => _step = 'Punching in…');
      final at = DateTime.now();
      try {
        await _punch.punchIn(selfie, location, place: place);
      } on EafsApiException catch (e) {
        if (e.statusCode != 0) rethrow;
        await _queue.addPunchIn(selfie, location, place, at);
        final left = await _queue.items();
        if (mounted) {
          setState(() => _pending = left);
          showMessage(context, 'No internet. Punch in saved at ${fmtTime(at)} and will be sent automatically.');
        }
        return;
      }
      if (mounted) showMessage(context, 'Punched in at ${fmtTime(DateTime.now())}. Have a good day!');
      await _load();
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
          _step = '';
        });
      }
    }
  }

  Future<void> _punchOut() async {
    final open = _open;
    final waitingIn = _pendingIn;
    if (open == null && waitingIn == null) return;
    final ok = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        title: const Text('Punch out now?'),
        content: const Text('After punching out you cannot punch in again today.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Not yet')),
          FilledButton(
              style: FilledButton.styleFrom(minimumSize: const Size(0, 44)),
              onPressed: () => Navigator.pop(context, true),
              child: const Text('Punch out')),
        ],
      ),
    );
    if (ok != true) return;
    final exempt = open != null ? open['location_exempt'] == true : waitingIn!.location == null;
    setState(() {
      _busy = true;
      _step = exempt ? 'Punching out…' : 'Checking location…';
    });
    try {
      Map<String, dynamic>? location;
      String? place;
      if (!exempt) {
        location = await _punch.currentLocation();
        place = await _punch.placeName(location);
      }
      setState(() => _step = 'Punching out…');
      final at = DateTime.now();
      var saved = false;
      if (open == null) {
        await _queue.addPunchOut(null, location, place, at);
        saved = true;
      } else {
        try {
          await _punch.punchOut('${open['id']}', location, place: place);
        } on EafsApiException catch (e) {
          if (e.statusCode != 0) rethrow;
          await _queue.addPunchOut('${open['id']}', location, place, at);
          saved = true;
        }
      }
      if (saved) {
        final left = await _queue.items();
        if (mounted) {
          setState(() => _pending = left);
          showMessage(context, 'Punch out saved at ${fmtTime(at)} and will be sent automatically.');
        }
        await _syncPending();
        return;
      }
      if (mounted) showMessage(context, 'Punched out at ${fmtTime(DateTime.now())}. See you tomorrow!');
      await _load();
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
          _step = '';
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final user = widget.session.user!;
    final now = DateTime.now();
    final record = _record;
    final shift = _today?['shift'] == null ? null : Map<String, dynamic>.from(_today!['shift'] as Map);
    final waitingOut = _pending.where((p) => p.kind == 'OUT' && p.error == null);
    final inAt = parseDate(record?['punched_in_at']) ?? _pendingIn?.capturedAt.toLocal();
    final outAt = parseDate(record?['punched_out_at']) ?? (waitingOut.isEmpty ? null : waitingOut.last.capturedAt.toLocal());
    final worked = inAt == null ? Duration.zero : (outAt ?? now).difference(inAt);
    final off = _today?['day_off'];
    final dayOff = off != null && off != false;
    final offLabel = off is Map && '${off['label'] ?? ''}'.isNotEmpty
        ? (off['kind'] == 'HOLIDAY' ? 'Holiday · ${off['label']}' : '${off['label']}')
        : 'Day off';

    final monthRows = _history.where((r) {
      final d = parseDate(r['attendance_date'] ?? r['punched_in_at']);
      return d != null && d.year == now.year && d.month == now.month;
    }).toList();
    final presentDays = monthRows.map((r) => '${r['attendance_date'] ?? r['punched_in_at']}'.substring(0, 10)).toSet().length;
    final lateDays = monthRows.where((r) => r['late_status'] == 'LATE').length;
    final status = <(String, Color)>[
      if (_state == 'OPEN') ('In at ${fmtTime(inAt)}', const Color(0xFF34D399)),
      if (_state == 'COMPLETED') ('${fmtTime(inAt)} – ${fmtTime(outAt)}', const Color(0xFF34D399)),
      if (_state == 'NOT_PUNCHED_IN' && !dayOff) ...[
        (_locationOff ? 'Location not needed' : 'GPS needed', const Color(0xFF93C5FD)),
        ('Selfie needed', const Color(0xFF93C5FD)),
      ],
      if (dayOff) (offLabel, const Color(0xFFFBBF24)),
      if (shift != null && !dayOff) ('Shift ${fmtTime(shift['starts_at'])} – ${fmtTime(shift['ends_at'])}', const Color(0xFFC4B5FD)),
    ];
    const days = ['MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT', 'SUN'];
    const months = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];

    return RefreshIndicator(
      onRefresh: () async {
        setState(() => _feedTick++);
        await _syncPending();
      },
      child: ListView(padding: const EdgeInsets.fromLTRB(20, 12, 20, 24), children: [
        Row(children: [
          CircleAvatar(
            radius: 22,
            backgroundColor: c.accentSoft,
            child: Text(user.initials, style: TextStyle(color: c.accent, fontWeight: FontWeight.w700, fontSize: 15)),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(greeting(now), style: TextStyle(fontSize: 12.5, color: c.muted, fontWeight: FontWeight.w500)),
              Text(user.name, maxLines: 1, overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontSize: 19, fontWeight: FontWeight.w700, letterSpacing: -0.2)),
            ]),
          ),
          NotificationBell(api: widget.session.api),
        ]),
        const SizedBox(height: 16),
        if (_pending.isNotEmpty) ...[
          _OfflineBanner(
            pending: _pending,
            onSend: _syncPending,
            onRemove: (id) async {
              await _queue.discard(id);
              final left = await _queue.items();
              if (mounted) setState(() => _pending = left);
            },
          ),
          const SizedBox(height: 12),
        ],
        if (_error != null && _pending.isEmpty) ...[
          EafsCard(
            child: Row(children: [
              Icon(Icons.cloud_off_outlined, color: GwTone.danger.fg(context)),
              const SizedBox(width: 12),
              Expanded(child: Text('Could not load today. Pull down to try again.', style: TextStyle(color: c.text))),
            ]),
          ),
          const SizedBox(height: 12),
        ],
        // Hero: date, live clock, the round punch button and today's status (Premium v2).
        Container(
          clipBehavior: Clip.antiAlias,
          decoration: BoxDecoration(color: EafsColors.hero, borderRadius: BorderRadius.circular(24)),
          child: Stack(children: [
            Positioned(
              right: -60,
              top: -60,
              child: Container(
                width: 220,
                height: 220,
                decoration: const BoxDecoration(
                  shape: BoxShape.circle,
                  gradient: RadialGradient(colors: [Color(0x593B82F6), Color(0x003B82F6)]),
                ),
              ),
            ),
            Padding(
              padding: const EdgeInsets.all(18),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text('${days[now.weekday - 1]}, ${now.day} ${months[now.month - 1]}',
                          style: const TextStyle(fontSize: 12, color: Color(0xFF9FB2CC), fontWeight: FontWeight.w600, letterSpacing: .5)),
                      const SizedBox(height: 2),
                      Text.rich(
                        TextSpan(children: [
                          TextSpan(text: fmtTime(now), style: const TextStyle(fontSize: 38, fontWeight: FontWeight.w800, letterSpacing: -0.5)),
                          TextSpan(text: ':${two(now.second)}', style: const TextStyle(fontSize: 18, color: Color(0xFF9FB2CC), fontWeight: FontWeight.w600)),
                        ]),
                        style: const TextStyle(color: Colors.white, fontFeatures: [FontFeature.tabularFigures()]),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        _state == 'OPEN' || _state == 'COMPLETED' ? 'Worked ${fmtDuration(worked)}' : (user.branchName.isEmpty ? 'Grazetech' : user.branchName),
                        style: const TextStyle(fontSize: 12.5, color: Color(0xFFC9D6E8)),
                      ),
                    ]),
                  ),
                  _HeroPunch(
                    state: _state,
                    dayOff: dayOff,
                    busy: _busy,
                    step: _step,
                    onIn: _punchIn,
                    onOut: _punchOut,
                  ),
                ]),
                if (status.isNotEmpty) ...[
                  const SizedBox(height: 16),
                  Wrap(spacing: 6, runSpacing: 6, children: [
                    for (final s in status)
                      Container(
                        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                        decoration: BoxDecoration(
                          color: Colors.white.withValues(alpha: .08),
                          borderRadius: BorderRadius.circular(999),
                          border: Border.all(color: Colors.white.withValues(alpha: .14)),
                        ),
                        child: Row(mainAxisSize: MainAxisSize.min, children: [
                          Container(width: 6, height: 6, decoration: BoxDecoration(color: s.$2, shape: BoxShape.circle)),
                          const SizedBox(width: 6),
                          Text(s.$1, style: const TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600, color: Color(0xFFE6EDF7))),
                        ]),
                      ),
                  ]),
                ],
              ]),
            ),
          ]),
        ),
        const SizedBox(height: 14),
        Row(children: [
          Expanded(child: _Stat(label: 'This month', value: '$presentDays', sub: 'days present', tone: GwTone.success, onTap: widget.openAttendance)),
          const SizedBox(width: 10),
          Expanded(child: _Stat(label: 'Late marks', value: '$lateDays', sub: 'this month', tone: lateDays > 0 ? GwTone.warning : GwTone.neutral, onTap: widget.openAttendance)),
          const SizedBox(width: 10),
          Expanded(child: _Stat(label: 'Leave left', value: _leave == null ? '—' : fmtDays(totalAvailable((_leave!['balances'] as List?) ?? const [])).split(' ').first,
              sub: _leave == null ? 'days' : 'days this year', tone: GwTone.info, onTap: widget.openLeave)),
        ]),
        const SizedBox(height: 20),
        const Text('Quick actions', style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
        const SizedBox(height: 12),
        GridView.count(
          crossAxisCount: 4,
          shrinkWrap: true,
          physics: const NeverScrollableScrollPhysics(),
          mainAxisSpacing: 12,
          crossAxisSpacing: 8,
          childAspectRatio: .78,
          children: [
            _Action(icon: Icons.event_note_outlined, label: 'Apply leave', tone: GwTone.brand, onTap: _applyLeave),
            _Action(icon: Icons.receipt_long_outlined, label: 'Payslips', tone: GwTone.success, onTap: widget.openProfile),
            _Action(icon: Icons.receipt_long_outlined, label: 'Expenses', tone: GwTone.warning,
                onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => ExpensesPage(session: widget.session)))),
            _Action(icon: Icons.note_add_outlined, label: 'Service report', tone: GwTone.info, onTap: widget.openReports),
            _Action(icon: Icons.folder_outlined, label: 'Documents', tone: GwTone.info, onTap: widget.openDocuments),
            _Action(icon: Icons.history_outlined, label: 'Attendance', tone: GwTone.danger, onTap: widget.openAttendance),
            _Action(icon: Icons.campaign_outlined, label: 'Announce-ments', tone: GwTone.brand,
                onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => AnnouncementsPage(api: widget.session.api)))),
            _Action(icon: Icons.notifications_none_rounded, label: 'Alerts', tone: GwTone.neutral,
                onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => NotificationsPage(api: widget.session.api)))),
          ],
        ),
        const SizedBox(height: 12),
        HomeFeed(api: widget.session.api, userName: user.name, refresh: _feedTick),
      ]),
    );
  }
}

/// Small figure card under the hero.
class _Stat extends StatelessWidget {
  const _Stat({required this.label, required this.value, required this.sub, required this.tone, required this.onTap});
  final String label;
  final String value;
  final String sub;
  final GwTone tone;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return EafsCard(
      onTap: onTap,
      padding: const EdgeInsets.all(12),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(label, style: TextStyle(fontSize: 11, color: c.muted, fontWeight: FontWeight.w600)),
        const SizedBox(height: 4),
        FittedBox(
          fit: BoxFit.scaleDown,
          alignment: Alignment.centerLeft,
          child: Text(value, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800, fontFeatures: [FontFeature.tabularFigures()])),
        ),
        const SizedBox(height: 2),
        Text(sub, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 11, color: tone.fg(context), fontWeight: FontWeight.w600)),
      ]),
    );
  }
}

/// Coloured square icon with a label (quick actions grid).
class _Action extends StatelessWidget {
  const _Action({required this.icon, required this.label, required this.tone, required this.onTap});
  final IconData icon;
  final String label;
  final GwTone tone;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: onTap,
        child: Column(children: [
          Container(
            width: 52,
            height: 52,
            decoration: BoxDecoration(color: tone.bg(context), borderRadius: BorderRadius.circular(16)),
            child: Icon(icon, color: tone.fg(context), size: 24),
          ),
          const SizedBox(height: 6),
          Text(label, textAlign: TextAlign.center, maxLines: 2,
              style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600, color: context.gw.text, height: 1.2)),
        ]),
      );
}

/// White round punch button inside the navy hero (Premium v2).
class _HeroPunch extends StatelessWidget {
  const _HeroPunch({required this.state, required this.dayOff, required this.busy, required this.step, required this.onIn, required this.onOut});
  final String state;
  final bool dayOff;
  final bool busy;
  final String step;
  final VoidCallback onIn;
  final VoidCallback onOut;

  @override
  Widget build(BuildContext context) {
    final completed = state == 'COMPLETED';
    final open = state == 'OPEN';
    final enabled = !busy && !completed && !(dayOff && !open);
    final (IconData icon, String title, Color colour) = completed
        ? (Icons.check_circle_outline, 'Done', const Color(0xFF12805C))
        : open
            ? (Icons.logout, 'Punch Out', const Color(0xFFC2282E))
            : dayOff
                ? (Icons.weekend_outlined, 'Day off', const Color(0xFF5B6779))
                : (Icons.power_settings_new, 'Punch In', EafsColors.primary);
    return Semantics(
      button: true,
      enabled: enabled,
      label: title,
      child: Container(
        width: 118,
        height: 118,
        decoration: BoxDecoration(shape: BoxShape.circle, boxShadow: [
          BoxShadow(color: Colors.white.withValues(alpha: enabled ? .10 : .04), spreadRadius: 8),
          BoxShadow(color: Colors.white.withValues(alpha: enabled ? .05 : .02), spreadRadius: 18),
          const BoxShadow(color: Color(0x59000000), blurRadius: 30, offset: Offset(0, 10)),
        ]),
        child: Material(
          color: Colors.white,
          shape: const CircleBorder(),
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            onTap: enabled ? (open ? onOut : onIn) : null,
            child: Center(
              child: busy
                  ? Column(mainAxisSize: MainAxisSize.min, children: [
                      const SizedBox(width: 28, height: 28, child: CircularProgressIndicator(strokeWidth: 3)),
                      const SizedBox(height: 8),
                      Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 10),
                        child: Text(step, textAlign: TextAlign.center, maxLines: 2,
                            style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: EafsColors.hero)),
                      ),
                    ])
                  : Column(mainAxisSize: MainAxisSize.min, children: [
                      Icon(icon, size: 30, color: colour),
                      const SizedBox(height: 4),
                      Text(title, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w800, color: EafsColors.hero)),
                    ]),
            ),
          ),
        ),
      ),
    );
  }
}

/// Punches saved on the phone without internet, sent automatically when online.
class _OfflineBanner extends StatelessWidget {
  const _OfflineBanner({required this.pending, required this.onSend, required this.onRemove});
  final List<PendingPunch> pending;
  final VoidCallback onSend;
  final void Function(String id) onRemove;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final waiting = pending.where((p) => p.error == null).toList();
    final failed = pending.where((p) => p.error != null).toList();
    return EafsCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (waiting.isNotEmpty)
          Row(children: [
            GwIconTile(Icons.cloud_upload_outlined, tone: GwTone.warning),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(waiting.length == 1 ? '1 punch saved offline' : '${waiting.length} punches saved offline',
                    style: const TextStyle(fontWeight: FontWeight.w600)),
                Text('Sent automatically when the internet is back. Your punch time is kept.',
                    style: TextStyle(fontSize: 12.5, color: c.muted)),
              ]),
            ),
            TextButton(onPressed: onSend, child: const Text('Send now')),
          ]),
        for (final f in failed) ...[
          if (waiting.isNotEmpty) const Divider(height: 20),
          Row(children: [
            GwIconTile(Icons.error_outline, tone: GwTone.danger),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('Punch ${f.kind == 'IN' ? 'in' : 'out'} at ${fmtTime(f.capturedAt.toLocal())} was not accepted',
                    style: const TextStyle(fontWeight: FontWeight.w600)),
                Text('${f.error}', style: TextStyle(fontSize: 12.5, color: c.muted)),
              ]),
            ),
            TextButton(onPressed: () => onRemove(f.id), child: const Text('Remove')),
          ]),
        ],
      ]),
    );
  }
}
