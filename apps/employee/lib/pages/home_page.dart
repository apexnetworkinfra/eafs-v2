import 'dart:async';

import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

import '../services/punch_service.dart';

/// Today's shift, the one big Punch button (In → Out → Day completed) and quick links.
class HomePage extends StatefulWidget {
  const HomePage({super.key, required this.session, required this.openReports, required this.openAttendance});
  final EafsSession session;
  final VoidCallback openReports;
  final VoidCallback openAttendance;

  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> {
  late final PunchService _punch = PunchService(widget.session.api);
  Map<String, dynamic>? _today;
  Object? _error;
  bool _busy = false;
  String _step = '';
  Timer? _ticker;

  @override
  void initState() {
    super.initState();
    _load();
    _ticker = Timer.periodic(const Duration(seconds: 30), (_) {
      if (mounted && _state == 'OPEN') setState(() {});
    });
  }

  @override
  void dispose() {
    _ticker?.cancel();
    super.dispose();
  }

  String get _state => '${_today?['state'] ?? 'NOT_PUNCHED_IN'}';
  Map<String, dynamic>? get _open =>
      _today?['attendance'] == null ? null : Map<String, dynamic>.from(_today!['attendance'] as Map);
  Map<String, dynamic>? get _record =>
      _open ?? (_today?['today'] == null ? null : Map<String, dynamic>.from(_today!['today'] as Map));

  Future<void> _load() async {
    try {
      final data = await widget.session.api.get('/api/v1/attendance/me/current');
      if (mounted) setState(() {
        _today = Map<String, dynamic>.from(data as Map);
        _error = null;
      });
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
      setState(() => _step = 'Getting your location…');
      final location = await _punch.currentLocation();
      setState(() => _step = 'Punching in…');
      await _punch.punchIn(selfie, location);
      if (mounted) showMessage(context, 'Punched in. Have a good day!');
      await _load();
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() {
        _busy = false;
        _step = '';
      });
    }
  }

  Future<void> _punchOut() async {
    final open = _open;
    if (open == null) return;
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
    setState(() {
      _busy = true;
      _step = 'Getting your location…';
    });
    try {
      final location = await _punch.currentLocation();
      setState(() => _step = 'Punching out…');
      await _punch.punchOut('${open['id']}', location);
      if (mounted) showMessage(context, 'Punched out. See you tomorrow!');
      await _load();
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() {
        _busy = false;
        _step = '';
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final user = widget.session.user!;
    final record = _record;
    final shift = _today?['shift'] == null ? null : Map<String, dynamic>.from(_today!['shift'] as Map);
    final inAt = parseDate(record?['punched_in_at']);
    final outAt = parseDate(record?['punched_out_at']);
    final worked = inAt == null ? Duration.zero : (outAt ?? DateTime.now()).difference(inAt);
    final dayOff = _today?['day_off'] == true;

    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(padding: const EdgeInsets.fromLTRB(20, 20, 20, 24), children: [
        Row(children: [
          CircleAvatar(
            radius: 22,
            backgroundColor: EafsColors.primaryTint,
            child: Text(user.initials, style: const TextStyle(color: EafsColors.primary, fontWeight: FontWeight.w700)),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(greeting(DateTime.now()), style: const TextStyle(color: EafsColors.muted, fontSize: 13)),
              Text(user.name, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w600)),
            ]),
          ),
          IconButton(tooltip: 'Refresh', onPressed: _load, icon: const Icon(Icons.refresh)),
        ]),
        const SizedBox(height: 20),
        if (_error != null)
          EafsCard(child: Text('$_error', style: const TextStyle(color: EafsColors.dangerInk)))
        else
          EafsCard(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Expanded(
                    child: Text(fmtDay(DateTime.now()),
                        style: const TextStyle(color: EafsColors.muted, fontWeight: FontWeight.w500))),
                if (user.branchName.isNotEmpty)
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                    decoration:
                        BoxDecoration(color: EafsColors.primarySoft, borderRadius: BorderRadius.circular(999)),
                    child: Text(user.branchName,
                        style: const TextStyle(color: EafsColors.primary, fontSize: 12, fontWeight: FontWeight.w600)),
                  ),
              ]),
              const SizedBox(height: 14),
              const Text("TODAY'S SHIFT",
                  style: TextStyle(color: EafsColors.muted, fontSize: 12, fontWeight: FontWeight.w600, letterSpacing: 0.6)),
              Text(
                dayOff
                    ? 'Day off'
                    : shift == null
                        ? 'No shift assigned'
                        : '${fmtTime(shift['starts_at'])} – ${fmtTime(shift['ends_at'])}',
                style: const TextStyle(fontSize: 26, fontWeight: FontWeight.w700, letterSpacing: -0.4),
              ),
              if (shift?['label'] != null)
                Text('${shift!['label']}', style: const TextStyle(color: EafsColors.muted)),
              const Divider(height: 28),
              Row(children: [
                _Stat('Punch in', fmtTime(inAt)),
                _Stat('Punch out', fmtTime(outAt)),
                _Stat('Worked', fmtDuration(worked)),
              ]),
            ]),
          ),
        const SizedBox(height: 20),
        _PunchButton(state: _state, busy: _busy, step: _step, worked: worked, onIn: _punchIn, onOut: _punchOut),
        const SizedBox(height: 20),
        Row(children: [
          Expanded(child: _QuickTile(icon: Icons.calendar_month_outlined, label: 'History', onTap: widget.openAttendance)),
          const SizedBox(width: 10),
          Expanded(child: _QuickTile(icon: Icons.description_outlined, label: 'Service report', onTap: widget.openReports)),
        ]),
      ]),
    );
  }
}

class _Stat extends StatelessWidget {
  const _Stat(this.label, this.value);
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) => Expanded(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(label, style: const TextStyle(color: EafsColors.muted, fontSize: 12)),
          const SizedBox(height: 2),
          Text(value, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
        ]),
      );
}

class _PunchButton extends StatelessWidget {
  const _PunchButton(
      {required this.state, required this.busy, required this.step, required this.worked, required this.onIn,
      required this.onOut});
  final String state;
  final bool busy;
  final String step;
  final Duration worked;
  final VoidCallback onIn;
  final VoidCallback onOut;

  @override
  Widget build(BuildContext context) {
    if (state == 'COMPLETED') {
      return Container(
        height: 64,
        alignment: Alignment.center,
        decoration: BoxDecoration(color: const Color(0xFFE2E8F0), borderRadius: BorderRadius.circular(EafsRadius.button)),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          const Icon(Icons.check_circle, color: EafsColors.success),
          const SizedBox(width: 10),
          Text('Day completed · ${fmtDuration(worked)}',
              style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600, color: EafsColors.body)),
        ]),
      );
    }
    final open = state == 'OPEN';
    return SizedBox(
      height: 64,
      child: FilledButton(
        style: FilledButton.styleFrom(
          backgroundColor: open ? EafsColors.ink : EafsColors.primary,
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(EafsRadius.button)),
          elevation: 4,
          shadowColor: const Color(0x470F766E),
        ),
        onPressed: busy ? null : (open ? onOut : onIn),
        child: busy
            ? Row(mainAxisSize: MainAxisSize.min, children: [
                const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2.5, color: Colors.white)),
                const SizedBox(width: 12),
                Text(step),
              ])
            : Row(children: [
                Icon(open ? Icons.logout : Icons.login),
                const SizedBox(width: 12),
                Expanded(
                    child: Text(open ? 'Punch Out' : 'Punch In',
                        style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w600))),
                Text(open ? 'GPS only' : 'Selfie + GPS', style: const TextStyle(fontSize: 12, color: Colors.white70)),
              ]),
      ),
    );
  }
}

class _QuickTile extends StatelessWidget {
  const _QuickTile({required this.icon, required this.label, required this.onTap});
  final IconData icon;
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => EafsCard(
        onTap: onTap,
        padding: const EdgeInsets.symmetric(vertical: 16, horizontal: 10),
        child: Column(children: [
          Icon(icon, color: EafsColors.primary),
          const SizedBox(height: 8),
          Text(label, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
        ]),
      );
}
