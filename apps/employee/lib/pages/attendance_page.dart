import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

/// Own attendance by month. Tap a day to see it and request a correction from HR.
/// Approved leave shows as "On leave"; pending/approved corrections show on their day.
class AttendancePage extends StatefulWidget {
  const AttendancePage({super.key, required this.session});
  final EafsSession session;

  @override
  State<AttendancePage> createState() => _AttendancePageState();
}

class _AttendancePageState extends State<AttendancePage> {
  late DateTime _month = DateTime(DateTime.now().year, DateTime.now().month);
  int _version = 0;

  @override
  void initState() {
    super.initState();
    leaveChanged.addListener(_changed);
  }

  @override
  void dispose() {
    leaveChanged.removeListener(_changed);
    super.dispose();
  }

  void _changed() {
    if (mounted) setState(() => _version++);
  }

  Future<Map<String, dynamic>> _load() async {
    final api = widget.session.api;
    final last = DateTime(_month.year, _month.month + 1, 0);
    final results = await Future.wait([
      api.get('/api/v1/attendance-management/calendar', query: {'year': '${_month.year}', 'month': '${_month.month}'}),
      api.get('/api/v1/corrections', query: {'start': isoDate(_month), 'end': isoDate(last), 'limit': '100'}),
    ]);
    return {'calendar': results[0], 'corrections': results[1]};
  }

  void _shift(int months) => setState(() {
        _month = DateTime(_month.year, _month.month + months);
        _version++;
      });

  Future<void> _open(Map<String, dynamic> day, List<Map<String, dynamic>> requests, DateTime today) async {
    final d = dateOnly(day['date'])!;
    final canRequest = !d.isAfter(today) && d.year == today.year && d.month == today.month;
    final sent = await showCorrectionSheet(context, widget.session.api, day: day, requests: requests, canRequest: canRequest);
    if (sent == true && mounted) {
      showMessage(context, 'Correction sent to HR');
      setState(() => _version++);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final now = DateTime.now();
    final today = DateTime(now.year, now.month, now.day);
    return AsyncView<Map<String, dynamic>>(
      key: ValueKey(_version),
      load: _load,
      builder: (context, data, reload) {
        final calendar = Map<String, dynamic>.from(data['calendar'] as Map);
        final corrections = ((data['corrections'] as Map)['records'] as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();
        final days = ((calendar['days'] as List?) ?? const [])
            .map((e) => Map<String, dynamic>.from(e as Map))
            .where((d) => !(dateOnly(d['date'])?.isAfter(today) ?? true))
            .toList()
            .reversed
            .toList();
        final present = days.where((d) => const {'PRESENT', 'WORKING', 'HALF_DAY', 'SHORT_DAY', 'OFF_DAY_WORK'}.contains(d['day_status'])).length;
        final late = days.where((d) => d['late_status'] == 'LATE').length;
        final leave = days.where((d) => d['day_status'] == 'ON_LEAVE').length;
        return RefreshIndicator(
          onRefresh: reload,
          child: ListView(padding: const EdgeInsets.all(EafsSpace.xl), children: [
            Row(children: [
              const Expanded(child: Text('Attendance', style: TextStyle(fontSize: 24, fontWeight: FontWeight.w700, letterSpacing: -0.3))),
              IconButton(tooltip: 'Previous month', onPressed: () => _shift(-1), icon: const Icon(Icons.chevron_left)),
              Text(fmtMonth(_month), style: const TextStyle(fontWeight: FontWeight.w600)),
              IconButton(
                tooltip: 'Next month',
                onPressed: _month.year == today.year && _month.month == today.month ? null : () => _shift(1),
                icon: const Icon(Icons.chevron_right),
              ),
            ]),
            const SizedBox(height: EafsSpace.md),
            Row(children: [
              _Summary('$present', 'Days worked', GwTone.success.fg(context)),
              const SizedBox(width: EafsSpace.sm),
              _Summary('$late', 'Late', GwTone.warning.fg(context)),
              const SizedBox(width: EafsSpace.sm),
              _Summary('$leave', 'On leave', GwTone.info.fg(context)),
            ]),
            const SizedBox(height: EafsSpace.sm),
            Text('Tap a day to see it or ask HR to correct it.', style: TextStyle(fontSize: 12, color: c.muted)),
            const SizedBox(height: EafsSpace.md),
            if (days.isEmpty)
              const EmptyState(icon: Icons.event_available_outlined, title: 'Nothing yet', message: 'Your days will appear here.')
            else
              for (final d in days) _DayTile(day: d, requests: corrections.where((r) => '${r['attendance_date']}' == '${d['date']}'.substring(0, 10)).toList(), onTap: _open, today: today),
          ]),
        );
      },
    );
  }
}

class _DayTile extends StatelessWidget {
  const _DayTile({required this.day, required this.requests, required this.onTap, required this.today});
  final Map<String, dynamic> day;
  final List<Map<String, dynamic>> requests;
  final void Function(Map<String, dynamic>, List<Map<String, dynamic>>, DateTime) onTap;
  final DateTime today;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final date = dateOnly(day['date']);
    final (label, tone) = dayStatus('${day['day_status']}');
    final open = requests.where((r) => r['status'] == 'PENDING' || r['status'] == 'APPROVED').toList();
    final punched = day['punched_in_at'] != null;
    final leave = day['leave'] is Map ? day['leave'] as Map : null;
    final sub = punched
        ? '${fmtTime(day['punched_in_at'])} – ${fmtTime(day['punched_out_at'])}${day['shift_label'] != null ? ' · ${day['shift_label']}' : ''}'
        : (leave != null ? '${leaveKindNames[leave['kind']] ?? leave['kind']}' : '${day['day_label'] ?? ''}');
    return Padding(
      padding: const EdgeInsets.only(bottom: EafsSpace.sm + 2),
      child: EafsCard(
        onTap: () => onTap(day, requests, today),
        child: Row(children: [
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(date == null ? '—' : fmtDay(date), style: const TextStyle(fontWeight: FontWeight.w600)),
              if (sub.isNotEmpty) ...[
                const SizedBox(height: 2),
                Text(sub, style: TextStyle(color: c.muted, fontSize: 13)),
              ],
            ]),
          ),
          Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
            GwPill(label, tone: tone),
            if (day['late_status'] == 'LATE') ...[const SizedBox(height: EafsSpace.xs), const GwPill('Late', tone: GwTone.warning)],
            if (open.isNotEmpty) ...[
              const SizedBox(height: EafsSpace.xs),
              GwPill('Correction ${statusLabel('${open.last['status']}').toLowerCase()}', tone: statusTone('${open.last['status']}')),
            ],
          ]),
        ]),
      ),
    );
  }
}

class _Summary extends StatelessWidget {
  const _Summary(this.value, this.label, this.colour);
  final String value;
  final String label;
  final Color colour;

  @override
  Widget build(BuildContext context) => Expanded(
        child: EafsCard(
          padding: const EdgeInsets.all(EafsSpace.md),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(value, style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: colour)),
            Text(label, style: TextStyle(color: context.gw.muted, fontSize: 12)),
          ]),
        ),
      );
}
