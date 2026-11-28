import 'dart:math' as math;

import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

/// Admin phone home (Premium v2): today's attendance ring, what needs action, quick actions, live punches.
class PhoneHomePage extends StatefulWidget {
  const PhoneHomePage({super.key, required this.session, required this.open});
  final EafsSession session;
  final void Function(String module) open;

  @override
  State<PhoneHomePage> createState() => _PhoneHomePageState();
}

class _PhoneHomePageState extends State<PhoneHomePage> {
  Map<String, dynamic>? _daily;
  int _corrections = 0;
  int _leave = 0;
  int _unsigned = 0;
  Object? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final api = widget.session.api;
    try {
      final d = Map<String, dynamic>.from(await api.get('/api/v1/attendance-management/daily') as Map);
      var corrections = 0, unsigned = 0, leave = 0;
      try {
        final l = await api.get('/api/v1/leave/requests', query: {'status': 'PENDING', 'limit': '1'}) as Map;
        leave = (l['pending_count'] as num).toInt();
      } catch (_) {}
      try {
        final c = await api.get('/api/v1/corrections', query: {'status': 'PENDING', 'limit': '100'}) as Map;
        corrections = (c['records'] as List).length;
      } catch (_) {}
      try {
        final r = await api.get('/api/v1/service-reports', query: {'limit': '100'}) as Map;
        unsigned = (r['records'] as List).where((e) => ((e as Map)['signed_copies'] ?? 0) == 0).length;
      } catch (_) {}
      if (mounted) {
        setState(() {
          _daily = d;
          _corrections = corrections;
          _leave = leave;
          _unsigned = unsigned;
          _error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final user = widget.session.user!;
    final d = _daily;
    final summary = Map<String, dynamic>.from((d?['summary'] as Map?) ?? const {});
    final live = Map<String, dynamic>.from((summary['live'] as Map?) ?? const {});
    int n(String k) => (live[k] as num?)?.toInt() ?? 0;
    final total = (summary['total_employees'] as num?)?.toInt() ?? 0;
    final present = (summary['present'] as num?)?.toInt() ?? 0;
    final records = ((d?['records'] as List?) ?? const []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    final punched = records.where((r) => r['punched_in_at'] != null).toList()
      ..sort((a, b) => '${b['punched_in_at']}'.compareTo('${a['punched_in_at']}'));
    final now = DateTime.now();

    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(padding: const EdgeInsets.fromLTRB(20, 12, 20, 24), children: [
        Row(children: [
          const GwLogo(size: 44),
          const SizedBox(width: 10),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${user.roleLabel} · ${user.name.split(' ').first}', style: TextStyle(fontSize: 12.5, color: c.muted, fontWeight: FontWeight.w500)),
              Text(user.isManager ? 'All branches' : user.branchName, maxLines: 1, overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w800)),
            ]),
          ),
          NotificationBell(api: widget.session.api),
        ]),
        const SizedBox(height: 16),
        if (_error != null)
          EafsCard(child: Text('Could not load today. Pull down to try again.', style: TextStyle(color: GwTone.danger.fg(context))))
        else if (d == null)
          const Padding(padding: EdgeInsets.all(40), child: Center(child: CircularProgressIndicator()))
        else ...[
          _Hero(present: present, total: total, kpis: [
            ('Working', n('WORKING'), Colors.white),
            ('Completed', n('PRESENT') + n('HALF_DAY') + n('SHORT_DAY'), Colors.white),
            ('Late', (summary['late'] as num?)?.toInt() ?? 0, const Color(0xFFFBBF24)),
            ('Absent', n('ABSENT'), const Color(0xFFF87171)),
            ('On leave', n('ON_LEAVE'), const Color(0xFFC4B5FD)),
            ('Out of range', n('OUT_OF_RANGE'), const Color(0xFFFDBA74)),
          ], stamp: 'TODAY · ${fmtDay(now).toUpperCase()} · UPDATED ${fmtTime(now)}'),
          const SizedBox(height: 18),
          Row(children: [
            const Expanded(child: Text('Needs your action', style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700))),
            if (_corrections + _unsigned + _leave > 0) GwPill('${_corrections + _unsigned + _leave}', tone: GwTone.danger),
          ]),
          const SizedBox(height: 8),
          EafsCard(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 2),
            child: Column(children: [
              _Todo(icon: Icons.history_outlined, tone: GwTone.warning, title: 'Attendance corrections', sub: 'Waiting for your decision', count: _corrections,
                  onTap: () => widget.open('Corrections & Leave')),
              Divider(height: 1, color: c.border),
              _Todo(icon: Icons.draw_outlined, tone: GwTone.info, title: 'Signed copies pending', sub: 'Service reports without customer signature', count: _unsigned,
                  onTap: () => widget.open('Service Reports')),
              Divider(height: 1, color: c.border),
              _Todo(icon: Icons.event_note_outlined, tone: GwTone.brand, title: 'Leave requests', sub: 'Waiting for your decision', count: _leave,
                  onTap: () => widget.open('Corrections & Leave')),
            ]),
          ),
          const SizedBox(height: 16),
          Row(children: [
            _Quick(icon: Icons.campaign_outlined, label: 'Announce', onTap: () => widget.open('Announcements')),
            _Quick(icon: Icons.beach_access_outlined, label: 'Holiday', onTap: () => widget.open('Holidays')),
            _Quick(icon: Icons.person_add_alt_outlined, label: 'New joining', onTap: () => widget.open('New Joining')),
            _Quick(icon: Icons.description_outlined, label: 'Reports', onTap: () => widget.open('Service Reports')),
          ]),
          const SizedBox(height: 18),
          Row(children: [
            const Expanded(child: Text('Live now', style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700))),
            TextButton(onPressed: () => widget.open('Live Attendance'), child: const Text('See all')),
          ]),
          if (punched.isEmpty)
            EafsCard(child: Text('No one has punched in yet today.', style: TextStyle(color: c.muted)))
          else
            EafsCard(
              padding: const EdgeInsets.symmetric(horizontal: 12),
              child: Column(children: [
                for (var i = 0; i < punched.length && i < 5; i++) ...[
                  if (i > 0) Divider(height: 1, color: c.border),
                  _LiveRow(row: punched[i]),
                ],
              ]),
            ),
        ],
      ]),
    );
  }
}

class _Hero extends StatelessWidget {
  const _Hero({required this.present, required this.total, required this.kpis, required this.stamp});
  final int present;
  final int total;
  final List<(String, int, Color)> kpis;
  final String stamp;

  @override
  Widget build(BuildContext context) => Container(
        clipBehavior: Clip.antiAlias,
        decoration: BoxDecoration(color: EafsColors.hero, borderRadius: BorderRadius.circular(24)),
        child: Stack(children: [
          Positioned(
            right: -70,
            top: -70,
            child: Container(
              width: 230,
              height: 230,
              decoration: const BoxDecoration(shape: BoxShape.circle, gradient: RadialGradient(colors: [Color(0x523B82F6), Color(0x003B82F6)])),
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(18, 16, 18, 14),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                SizedBox(
                  width: 112,
                  height: 112,
                  child: CustomPaint(
                    painter: _Ring(total == 0 ? 0 : present / total),
                    child: Center(
                      child: Column(mainAxisSize: MainAxisSize.min, children: [
                        Text('$present', style: const TextStyle(color: Colors.white, fontSize: 26, fontWeight: FontWeight.w800)),
                        Text('of $total in', style: const TextStyle(color: Color(0xFF9FB2CC), fontSize: 11, fontWeight: FontWeight.w600)),
                      ]),
                    ),
                  ),
                ),
                const SizedBox(width: 16),
                Expanded(
                  child: Wrap(runSpacing: 10, children: [
                    for (final k in kpis)
                      SizedBox(
                        width: 90,
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text('${k.$2}', style: TextStyle(color: k.$3, fontSize: 17, fontWeight: FontWeight.w800)),
                          Text(k.$1, style: const TextStyle(color: Color(0xFF9FB2CC), fontSize: 11, fontWeight: FontWeight.w600)),
                        ]),
                      ),
                  ]),
                ),
              ]),
              const SizedBox(height: 12),
              Text(stamp, style: const TextStyle(color: Color(0xFF9FB2CC), fontSize: 11, fontWeight: FontWeight.w600, letterSpacing: .4)),
            ]),
          ),
        ]),
      );
}

class _Ring extends CustomPainter {
  _Ring(this.value);
  final double value;

  @override
  void paint(Canvas canvas, Size size) {
    final rect = (Offset.zero & size).deflate(6);
    final p = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 10
      ..strokeCap = StrokeCap.round;
    canvas.drawArc(rect, 0, math.pi * 2, false, p..color = Colors.white.withValues(alpha: .12));
    if (value > 0) canvas.drawArc(rect, -math.pi / 2, math.pi * 2 * value.clamp(0, 1), false, p..color = const Color(0xFF34D399));
  }

  @override
  bool shouldRepaint(_Ring old) => old.value != value;
}

class _Todo extends StatelessWidget {
  const _Todo({required this.icon, required this.tone, required this.title, required this.sub, required this.count, required this.onTap});
  final IconData icon;
  final GwTone tone;
  final String title;
  final String sub;
  final int count;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 10),
          child: Row(children: [
            GwIconTile(icon, tone: tone, size: 38),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(title, style: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w700)),
                Text(sub, style: TextStyle(fontSize: 12, color: context.gw.muted)),
              ]),
            ),
            Container(
              constraints: const BoxConstraints(minWidth: 26),
              height: 26,
              padding: const EdgeInsets.symmetric(horizontal: 6),
              alignment: Alignment.center,
              decoration: BoxDecoration(color: tone.bg(context), borderRadius: BorderRadius.circular(13)),
              child: Text('$count', style: TextStyle(color: tone.fg(context), fontWeight: FontWeight.w800, fontSize: 12.5)),
            ),
          ]),
        ),
      );
}

class _Quick extends StatelessWidget {
  const _Quick({required this.icon, required this.label, required this.onTap});
  final IconData icon;
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return Expanded(
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: onTap,
        child: Column(children: [
          Container(
            width: 52,
            height: 52,
            decoration: BoxDecoration(color: c.surface, borderRadius: BorderRadius.circular(16), border: Border.all(color: c.border)),
            child: Icon(icon, color: c.accent),
          ),
          const SizedBox(height: 6),
          Text(label, style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600, color: c.text)),
        ]),
      ),
    );
  }
}

class _LiveRow extends StatelessWidget {
  const _LiveRow({required this.row});
  final Map<String, dynamic> row;

  static const _status = {
    'WORKING': ('Working', GwTone.success),
    'PRESENT': ('Present', GwTone.brand),
    'HALF_DAY': ('Half day', GwTone.warning),
    'SHORT_DAY': ('Short day', GwTone.warning),
    'INCOMPLETE': ('Incomplete', GwTone.danger),
    'OFF_DAY_WORK': ('Off-day work', GwTone.info),
  };

  @override
  Widget build(BuildContext context) {
    final name = '${row['employee_name'] ?? row['name'] ?? ''}';
    final initials = name.trim().split(RegExp(r'\s+')).where((p) => p.isNotEmpty).take(2).map((p) => p[0].toUpperCase()).join();
    final s = _status['${row['day_status']}'] ?? ('${row['day_status'] ?? ''}', GwTone.neutral);
    final late = row['late_status'] == 'LATE';
    final place = row['in_place'] ?? (row['location_rule'] == 'OFF' ? 'Location off' : row['branch_name'] ?? '');
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 9),
      child: Row(children: [
        CircleAvatar(radius: 17, backgroundColor: context.gw.accentSoft, child: Text(initials, style: TextStyle(color: context.gw.accent, fontSize: 12, fontWeight: FontWeight.w800))),
        const SizedBox(width: 10),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(name, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w700)),
            Text('In ${fmtTime(row['punched_in_at'])} · $place', maxLines: 1, overflow: TextOverflow.ellipsis,
                style: TextStyle(fontSize: 11.5, color: context.gw.muted)),
          ]),
        ),
        GwPill(late ? 'Late' : s.$1, tone: late ? GwTone.warning : s.$2),
      ]),
    );
  }
}
