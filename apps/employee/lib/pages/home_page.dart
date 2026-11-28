import 'dart:async';

import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

import '../services/offline_queue.dart';
import '../services/punch_service.dart';

/// Employee home (approved design "round Punch In"): shift + live clock, the big round
/// punch button (In → Out → Day completed), today's status and this week at a glance.
class HomePage extends StatefulWidget {
  const HomePage({super.key, required this.session, required this.openReports, required this.openAttendance});
  final EafsSession session;
  final VoidCallback openReports;
  final VoidCallback openAttendance;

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

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _syncPending();
    GwPush.start(widget.session, app: 'EMPLOYEE');
    GwPush.received.addListener(_onPush);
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
    _clock?.cancel();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _syncPending();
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
        final rows = await api.get('/api/v1/attendance/me/history', query: {'limit': '14'}) as List;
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
    final label = TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600, letterSpacing: .7, color: c.muted);
    final number = const TextStyle(fontSize: 19, fontWeight: FontWeight.w600, fontFeatures: [FontFeature.tabularFigures()]);

    return RefreshIndicator(
      onRefresh: () async {
        setState(() => _feedTick++);
        await _syncPending();
      },
      child: ListView(padding: const EdgeInsets.fromLTRB(20, 16, 20, 20), children: [
        Row(children: [
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text([if (user.employeeCode != null) user.employeeCode!, if (user.branchName.isNotEmpty) user.branchName].join(' · '),
                  style: TextStyle(fontSize: 12, color: c.muted, fontWeight: FontWeight.w500)),
              const SizedBox(height: 4),
              Text('${greeting(now)}, ${user.name.split(' ').first}',
                  style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w700, letterSpacing: -0.3)),
            ]),
          ),
          const GwLogo(size: 44),
        ]),
        const SizedBox(height: 20),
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
        if (_error != null && _pending.isEmpty)
          EafsCard(
            child: Row(children: [
              Icon(Icons.cloud_off_outlined, color: GwTone.danger.fg(context)),
              const SizedBox(width: 12),
              Expanded(child: Text('Could not load today. Pull down to try again.', style: TextStyle(color: c.text))),
            ]),
          )
        else
          EafsCard(
            child: Row(children: [
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text("TODAY'S SHIFT", style: label),
                  const SizedBox(height: 4),
                  Text(
                    dayOff
                        ? offLabel
                        : shift == null
                            ? 'No shift'
                            : '${fmtTime(shift['starts_at'])} – ${fmtTime(shift['ends_at'])}',
                    style: number,
                  ),
                ]),
              ),
              Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
                Text('NOW', style: label),
                const SizedBox(height: 4),
                Text('${fmtTime(now)}:${two(now.second)}', style: number.copyWith(color: c.accent)),
              ]),
            ]),
          ),
        const SizedBox(height: 28),
        Center(
          child: _RoundPunch(
            state: _state,
            dayOff: dayOff,
            busy: _busy,
            step: _step,
            worked: worked,
            onIn: _punchIn,
            onOut: _punchOut,
            locationOff: _locationOff,
          ),
        ),
        const SizedBox(height: 22),
        Wrap(alignment: WrapAlignment.center, spacing: 8, runSpacing: 8, children: [
          if (_state == 'OPEN') ...[
            GwPill('In at ${fmtTime(inAt)}', tone: GwTone.success, dot: true),
            GwPill('Worked ${fmtDuration(worked)}', tone: GwTone.brand),
          ] else if (_state == 'COMPLETED') ...[
            GwPill('${fmtTime(inAt)} – ${fmtTime(outAt)}', tone: GwTone.success, dot: true),
            GwPill('Worked ${fmtDuration(worked)}', tone: GwTone.brand),
          ] else ...[
            const GwPill('Not punched in', dot: true),
            GwPill(_locationOff ? 'Selfie needed' : 'Selfie + location needed', tone: GwTone.brand),
          ],
        ]),
        const SizedBox(height: 28),
        _WeekStrip(history: _history, onTap: widget.openAttendance),
        const SizedBox(height: 16),
        Row(children: [
          Expanded(child: _QuickTile(icon: Icons.history, label: 'Attendance history', onTap: widget.openAttendance)),
          const SizedBox(width: 10),
          Expanded(child: _QuickTile(icon: Icons.note_add_outlined, label: 'New service report', onTap: widget.openReports)),
        ]),
        const SizedBox(height: 24),
        HomeFeed(api: widget.session.api, userName: user.name, refresh: _feedTick),
      ]),
    );
  }
}

/// The big round button with a soft brand glow (approved design).
class _RoundPunch extends StatelessWidget {
  const _RoundPunch({required this.state, required this.dayOff, required this.busy, required this.step,
    required this.worked, required this.onIn, required this.onOut, this.locationOff = false});
  final bool locationOff;
  final String state;
  final bool dayOff;
  final bool busy;
  final String step;
  final Duration worked;
  final VoidCallback onIn;
  final VoidCallback onOut;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final dark = context.isDark;
    final completed = state == 'COMPLETED';
    final open = state == 'OPEN';
    final enabled = !busy && !completed && !(dayOff && !open);

    final IconData icon;
    final String title;
    final String hint;
    Color iconColour = c.accent;
    if (completed) {
      icon = Icons.check_circle_outline;
      title = 'Day completed';
      hint = fmtDuration(worked).toUpperCase();
      iconColour = GwTone.success.fg(context);
    } else if (open) {
      icon = Icons.logout;
      title = 'Punch Out';
      hint = locationOff ? 'ONE TAP' : 'GPS ONLY';
    } else if (dayOff) {
      icon = Icons.weekend_outlined;
      title = 'Day off';
      hint = 'NO SHIFT TODAY';
      iconColour = c.muted;
    } else {
      icon = Icons.power_settings_new;
      title = 'Punch In';
      hint = locationOff ? 'SELFIE' : 'SELFIE + GPS';
    }

    final glow = dark
        ? const [
            BoxShadow(color: Color(0x290B4F8A), spreadRadius: 14),
            BoxShadow(color: Color(0x140B4F8A), spreadRadius: 30),
            BoxShadow(color: Color(0x732878C7), blurRadius: 64),
          ]
        : const [
            BoxShadow(color: Color(0x120B4F8A), spreadRadius: 14),
            BoxShadow(color: Color(0x0A0B4F8A), spreadRadius: 30),
            BoxShadow(color: Color(0x2E0B4F8A), blurRadius: 40, offset: Offset(0, 18)),
          ];

    return Semantics(
      button: true,
      enabled: enabled,
      label: '$title. $hint',
      child: Container(
        width: 212,
        height: 212,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          boxShadow: enabled || busy ? glow : const [],
        ),
        child: Material(
          color: dark ? const Color(0xFF111B2C) : Colors.white,
          shape: CircleBorder(side: BorderSide(color: dark ? const Color(0xFF2D5A8E) : const Color(0xFFBFD4EA))),
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            onTap: enabled ? (open ? onOut : onIn) : null,
            child: Center(
              child: busy
                  ? Column(mainAxisSize: MainAxisSize.min, children: [
                      SizedBox(width: 40, height: 40, child: CircularProgressIndicator(strokeWidth: 3, color: c.accent)),
                      const SizedBox(height: 14),
                      Text(step, style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: c.text)),
                    ])
                  : Column(mainAxisSize: MainAxisSize.min, children: [
                      Icon(icon, size: 42, color: iconColour),
                      const SizedBox(height: 10),
                      Text(title, style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700, color: c.text)),
                      const SizedBox(height: 6),
                      Text(hint, style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600, letterSpacing: 1, color: c.muted)),
                    ]),
            ),
          ),
        ),
      ),
    );
  }
}

/// Mon–Sun of this week: present (green), late (amber), today (blue), nothing yet (grey).
class _WeekStrip extends StatelessWidget {
  const _WeekStrip({required this.history, required this.onTap});
  final List<Map<String, dynamic>> history;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final now = DateTime.now();
    final today = DateTime(now.year, now.month, now.day);
    final monday = today.subtract(Duration(days: today.weekday - 1));
    final byDay = <String, Map<String, dynamic>>{};
    for (final r in history) {
      final d = parseDate(r['attendance_date'] ?? r['punched_in_at']);
      if (d != null) byDay['${d.year}-${d.month}-${d.day}'] = r;
    }
    const names = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
    final present = GwTone.success.fg(context);
    final late = GwTone.warning.fg(context);

    return Column(children: [
      Row(children: [
        for (var i = 0; i < 7; i++)
          Expanded(
            child: Builder(builder: (context) {
              final day = monday.add(Duration(days: i));
              final r = byDay['${day.year}-${day.month}-${day.day}'];
              final isToday = day == today;
              final dot = r == null
                  ? (isToday ? c.accent : c.empty)
                  : (r['late_status'] == 'LATE' ? late : present);
              return Padding(
                padding: EdgeInsets.only(left: i == 0 ? 0 : 3, right: i == 6 ? 0 : 3),
                child: InkWell(
                  onTap: onTap,
                  borderRadius: BorderRadius.circular(10),
                  child: Container(
                    height: 58,
                    decoration: BoxDecoration(
                      color: isToday ? c.accentSoft : c.surface,
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(color: isToday ? c.accent : c.border),
                    ),
                    child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                      Text(names[i], style: TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: c.muted)),
                      const SizedBox(height: 6),
                      Container(width: 8, height: 8, decoration: BoxDecoration(color: dot, shape: BoxShape.circle)),
                    ]),
                  ),
                ),
              );
            }),
          ),
      ]),
      const SizedBox(height: 8),
      Row(mainAxisAlignment: MainAxisAlignment.center, children: [
        _Key('Present', present),
        const SizedBox(width: 14),
        _Key('Late', late),
        const SizedBox(width: 14),
        _Key('Today', c.accent),
      ]),
    ]);
  }
}

class _Key extends StatelessWidget {
  const _Key(this.label, this.colour);
  final String label;
  final Color colour;

  @override
  Widget build(BuildContext context) => Row(mainAxisSize: MainAxisSize.min, children: [
        Container(width: 7, height: 7, decoration: BoxDecoration(color: colour, shape: BoxShape.circle)),
        const SizedBox(width: 5),
        Text(label, style: TextStyle(fontSize: 11.5, color: context.gw.muted)),
      ]);
}

class _QuickTile extends StatelessWidget {
  const _QuickTile({required this.icon, required this.label, required this.onTap});
  final IconData icon;
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => EafsCard(
        onTap: onTap,
        padding: const EdgeInsets.symmetric(vertical: 14, horizontal: 12),
        child: Row(children: [
          Icon(icon, color: context.gw.accent, size: 22),
          const SizedBox(width: 10),
          Expanded(child: Text(label, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13))),
        ]),
      );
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
