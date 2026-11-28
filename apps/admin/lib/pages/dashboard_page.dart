import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

String _isoDay(DateTime d) => '${d.year}-${two(d.month)}-${two(d.day)}';

/// Operational overview (design brief §11.1): summary cards, attendance overview,
/// branch overview, joining in progress and latest punches. Only real data is shown.
class DashboardPage extends StatelessWidget {
  const DashboardPage({super.key, required this.session, required this.open});
  final EafsSession session;
  final void Function(String module) open;

  Future<_DashData> _load() async {
    final api = session.api;
    final today = DateTime.now();
    final range = {'start': _isoDay(today.subtract(const Duration(days: 6))), 'end': _isoDay(today), 'limit': '8'};
    final summary = Map<String, dynamic>.from(await api.get('/api/v1/admin/dashboard/attendance', query: range) as Map);

    List<Map<String, dynamic>> joining = [];
    try {
      final j = await api.get('/api/v1/joining', query: {'status': 'DRAFT', 'limit': '100'}) as Map;
      joining = List<Map<String, dynamic>>.from((j['records'] as List).map((e) => Map<String, dynamic>.from(e as Map)));
    } catch (_) {
      // Joining is optional on the dashboard.
    }

    final branches = <Map<String, dynamic>>[];
    if (session.user!.isManager) {
      try {
        final rows = await api.get('/api/v1/branches', query: {'active_only': 'true'}) as List;
        final day = {'start': _isoDay(today), 'end': _isoDay(today), 'limit': '1'};
        for (final b in rows.take(6)) {
          final branch = Map<String, dynamic>.from(b as Map);
          final s = await api.get('/api/v1/admin/dashboard/attendance', query: {...day, 'branch': '${branch['name']}'}) as Map;
          branches.add({...branch, 'kpis': Map<String, dynamic>.from(s['kpis'] as Map)});
        }
      } catch (_) {
        // Branch overview is optional.
      }
    }
    // Waiting for a decision (each count is optional).
    final waiting = <String, int>{};
    Future<void> count(String key, String path, {String field = 'pending_count'}) async {
      try {
        final r = await api.get(path, query: {'status': 'PENDING', 'limit': field == 'records' ? '100' : '1'}) as Map;
        waiting[key] = field == 'records' ? (r['records'] as List).length : (r[field] as num).toInt();
      } catch (_) {}
    }
    await Future.wait([
      count('leave', '/api/v1/leave/requests'),
      count('corrections', '/api/v1/corrections', field: 'records'),
      count('expenses', '/api/v1/expenses'),
    ]);
    try {
      final d = await api.get('/api/v1/attendance-management/daily', query: {'limit': '100'}) as Map;
      waiting['face'] = (d['records'] as List).where((r) => r is Map && r['face'] is Map && r['face']['result'] != 'MATCH' && r['face']['reviewed_at'] == null).length;
    } catch (_) {}
    return _DashData(summary, joining, branches, waiting);
  }

  @override
  Widget build(BuildContext context) {
    final user = session.user!;
    return AsyncView<_DashData>(
      load: _load,
      builder: (context, data, reload) {
        final k = Map<String, dynamic>.from(data.summary['kpis'] as Map? ?? {});
        int n(String key) => (k[key] as num?)?.toInt() ?? 0;
        final total = n('total_employees');
        final present = n('present');
        final rate = (k['attendance_percentage'] as num?)?.toDouble();
        final trend = (k['trend_points'] as num?)?.toDouble();
        final series = List<Map<String, dynamic>>.from(
            ((data.summary['series'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)));
        final records = List<Map<String, dynamic>>.from(
            ((data.summary['records'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)));

        final cards = [
          _Metric('Total employees', '$total', user.isManager ? 'All branches' : user.branchName, Icons.groups_outlined, GwTone.brand),
          _Metric('Present today', '$present', total == 0 ? 'No employees yet' : '${(present * 100 / total).round()}% of employees',
              Icons.check_circle_outline, GwTone.success),
          _Metric('Absent today', '${n('absent')}', 'Shift started, no punch', Icons.cancel_outlined, GwTone.danger),
          _Metric('On leave', '${n('leave')}', 'Approved leave today', Icons.flight_takeoff_outlined, GwTone.info),
          _Metric('Late arrivals', '${n('late')}', 'After shift start', Icons.schedule_outlined, GwTone.warning),
          _Metric('Working now', '${n('on_duty')}', 'Punched in, not out', Icons.monitor_heart_outlined, GwTone.brand),
          _Metric('Attendance rate', rate == null ? '—' : '${rate.toStringAsFixed(0)}%',
              trend == null ? 'Last 7 days' : '${trend >= 0 ? '+' : ''}${trend.toStringAsFixed(1)} pts vs previous 7 days',
              Icons.insights_outlined, GwTone.success),
          _Metric('Joining in progress', '${data.joining.length}', 'Draft joining forms', Icons.person_add_alt_outlined,
              GwTone.neutral, onTap: () => open('New Joining')),
        ];

        return RefreshIndicator(
          onRefresh: reload,
          child: LayoutBuilder(builder: (context, box) {
            final pad = box.maxWidth < 600 ? 16.0 : 24.0;
            final twoCol = box.maxWidth >= 980;
            final overview = _AttendanceChart(series: series);
            final latest = _LatestPunches(records: records, onAll: () => open('Live Attendance'));
            final joiningCard = Column(children: [
              _Waiting(counts: data.waiting, open: open),
              const SizedBox(height: 16),
              _JoiningList(rows: data.joining, onAll: () => open('New Joining')),
            ]);
            return ListView(padding: EdgeInsets.all(pad), children: [
              GwHero(
                eyebrow: '${fmtDay(DateTime.now())} · ${user.roleLabel}',
                title: '${greeting(DateTime.now())}, ${user.name.split(' ').first}',
                subtitle: total == 0 ? 'No employees yet' : '$present of $total at work today',
                stats: [
                  GwHeroStat('${n('late')}', 'late', tone: GwTone.warning),
                  GwHeroStat('${n('absent')}', 'absent', tone: GwTone.danger),
                  GwHeroStat('${n('leave')}', 'on leave', tone: GwTone.info),
                ],
                actions: [
                  OutlinedButton.icon(onPressed: () => open('Live Attendance'), icon: const Icon(Icons.monitor_heart_outlined, size: 18), label: const Text('Live attendance')),
                  OutlinedButton.icon(onPressed: reload, icon: const Icon(Icons.refresh, size: 18), label: const Text('Refresh')),
                  FilledButton.icon(
                    onPressed: () => open('New Joining'),
                    icon: const Icon(Icons.person_add_alt, size: 18),
                    label: const Text('New joining'),
                  ),
                ],
              ),
              SizedBox(height: pad),
              GridView.builder(
                shrinkWrap: true,
                physics: const NeverScrollableScrollPhysics(),
                gridDelegate: SliverGridDelegateWithMaxCrossAxisExtent(
                  maxCrossAxisExtent: 300,
                  mainAxisSpacing: 16,
                  crossAxisSpacing: 16,
                  mainAxisExtent: box.maxWidth < 600 ? 128 : 136,
                ),
                itemCount: cards.length,
                itemBuilder: (_, i) => cards[i],
              ),
              SizedBox(height: pad),
              if (twoCol)
                IntrinsicHeight(
                  child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    Expanded(flex: 2, child: overview),
                    const SizedBox(width: 24),
                    Expanded(child: joiningCard),
                  ]),
                )
              else ...[overview, const SizedBox(height: 16), joiningCard],
              if (data.branches.isNotEmpty) ...[
                SizedBox(height: pad),
                Wrap(spacing: 16, runSpacing: 16, children: [
                  for (final b in data.branches)
                    SizedBox(
                      width: twoCol ? (box.maxWidth - pad * 2 - 16) / 2 : box.maxWidth - pad * 2,
                      child: _BranchCard(b),
                    ),
                ]),
              ],
              SizedBox(height: pad),
              latest,
            ]);
          }),
        );
      },
    );
  }
}

class _DashData {
  _DashData(this.summary, this.joining, this.branches, this.waiting);
  final Map<String, dynamic> summary;
  final List<Map<String, dynamic>> joining;
  final List<Map<String, dynamic>> branches;
  final Map<String, int> waiting;
}

/// "Waiting for you": decisions pending in each module.
class _Waiting extends StatelessWidget {
  const _Waiting({required this.counts, required this.open});
  final Map<String, int> counts;
  final void Function(String) open;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final items = [
      ('leave', 'Leave requests', Icons.event_note_outlined, GwTone.brand, 'Corrections & Leave'),
      ('corrections', 'Attendance corrections', Icons.history_outlined, GwTone.warning, 'Corrections & Leave'),
      ('expenses', 'Expense claims', Icons.receipt_long_outlined, GwTone.success, 'Expense Claims'),
      ('face', 'Face checks to review', Icons.face_retouching_natural_outlined, GwTone.danger, 'Live Attendance'),
    ];
    return GwSection(
      title: 'Waiting for you',
      padding: const EdgeInsets.fromLTRB(20, 20, 20, 8),
      child: Column(children: [
        for (final i in items)
          ListTile(
            contentPadding: EdgeInsets.zero,
            minTileHeight: kEafsMinTouch,
            leading: GwIconTile(i.$3, tone: i.$4, size: 34),
            title: Text(i.$2, style: const TextStyle(fontWeight: FontWeight.w600)),
            trailing: Row(mainAxisSize: MainAxisSize.min, children: [
              (counts[i.$1] ?? 0) > 0 ? GwPill('${counts[i.$1]}', tone: GwTone.danger) : Text('0', style: TextStyle(color: c.muted)),
              Icon(Icons.chevron_right, color: c.muted),
            ]),
            onTap: () => open(i.$5),
          ),
      ]),
    );
  }
}

class _Metric extends StatelessWidget {
  const _Metric(this.label, this.value, this.note, this.icon, this.tone, {this.onTap});
  final String label;
  final String value;
  final String note;
  final IconData icon;
  final GwTone tone;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return EafsCard(
      onTap: onTap,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Expanded(child: Text(label, style: TextStyle(fontSize: 13, fontWeight: FontWeight.w500, color: c.muted))),
          GwIconTile(icon, tone: tone, size: 30),
        ]),
        const Spacer(),
        Text(value,
            style: const TextStyle(fontSize: 30, fontWeight: FontWeight.w700, letterSpacing: -0.6, height: 1,
                fontFeatures: [FontFeature.tabularFigures()])),
        const SizedBox(height: 8),
        Text(note, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 12.5, color: c.muted)),
      ]),
    );
  }
}

class _AttendanceChart extends StatelessWidget {
  const _AttendanceChart({required this.series});
  final List<Map<String, dynamic>> series;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    const days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
    return GwSection(
      title: 'Attendance overview',
      subtitle: 'Present each day · last 7 days',
      trailing: Wrap(spacing: 14, children: [
        _Legend('On time', GwTone.success.fg(context)),
        _Legend('Late', GwTone.warning.fg(context)),
      ]),
      child: series.isEmpty
          ? Padding(
              padding: const EdgeInsets.symmetric(vertical: 40),
              child: Center(child: Text('No attendance in the last 7 days', style: TextStyle(color: c.muted))),
            )
          : SizedBox(
              height: 230,
              child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                for (final s in series)
                  Expanded(
                    child: Builder(builder: (context) {
                      final eligible = (s['eligible'] as num?)?.toInt() ?? 0;
                      final present = (s['present'] as num?)?.toInt() ?? 0;
                      final late = (s['late'] as num?)?.toInt() ?? 0;
                      final share = eligible == 0 ? 0.0 : (present / eligible).clamp(0.0, 1.0);
                      final date = parseDate(s['date']);
                      final isToday = date != null && _isoDay(date) == _isoDay(DateTime.now());
                      return Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 8),
                        child: Column(mainAxisAlignment: MainAxisAlignment.end, children: [
                          Text(eligible == 0 ? '—' : '${(share * 100).round()}%',
                              style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: c.muted)),
                          const SizedBox(height: 6),
                          Container(
                            width: double.infinity,
                            height: 170 * share + 2,
                            constraints: const BoxConstraints(maxWidth: 46),
                            clipBehavior: Clip.antiAlias,
                            decoration: BoxDecoration(
                              color: c.empty,
                              borderRadius: const BorderRadius.vertical(top: Radius.circular(6)),
                            ),
                            child: Column(children: [
                              if (present > 0 && late > 0)
                                Expanded(flex: late, child: Container(color: GwTone.warning.fg(context))),
                              if (present - late > 0)
                                Expanded(flex: present - late, child: Container(color: GwTone.success.fg(context))),
                            ]),
                          ),
                          const SizedBox(height: 8),
                          Text(isToday ? 'Today' : (date == null ? '' : days[date.weekday - 1]),
                              style: TextStyle(
                                  fontSize: 12,
                                  fontWeight: isToday ? FontWeight.w600 : FontWeight.w400,
                                  color: isToday ? c.text : c.muted)),
                        ]),
                      );
                    }),
                  ),
              ]),
            ),
    );
  }
}

class _Legend extends StatelessWidget {
  const _Legend(this.label, this.colour);
  final String label;
  final Color colour;

  @override
  Widget build(BuildContext context) => Row(mainAxisSize: MainAxisSize.min, children: [
        Container(width: 10, height: 10, decoration: BoxDecoration(color: colour, borderRadius: BorderRadius.circular(3))),
        const SizedBox(width: 6),
        Text(label, style: TextStyle(fontSize: 12.5, color: context.gw.muted)),
      ]);
}

class _JoiningList extends StatelessWidget {
  const _JoiningList({required this.rows, required this.onAll});
  final List<Map<String, dynamic>> rows;
  final VoidCallback onAll;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return GwSection(
      title: 'Joining in progress',
      trailing: TextButton(onPressed: onAll, child: const Text('View all')),
      child: rows.isEmpty
          ? Padding(
              padding: const EdgeInsets.symmetric(vertical: 24),
              child: Text('No draft joining forms', style: TextStyle(color: c.muted)),
            )
          : Column(children: [
              for (final r in rows.take(5))
                Container(
                  padding: const EdgeInsets.symmetric(vertical: 10),
                  decoration: BoxDecoration(border: Border(top: BorderSide(color: c.border))),
                  child: Row(children: [
                    CircleAvatar(
                      radius: 18,
                      backgroundColor: c.chip,
                      child: Text(_initials('${r['name'] ?? ''}'),
                          style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: c.text)),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text('${r['name']}'.isEmpty ? 'Unnamed draft' : '${r['name']}',
                            style: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w600)),
                        Text(['${r['branch_name'] ?? ''}', 'Updated ${fmtDate(r['updated_at'])}'].where((s) => s.isNotEmpty).join(' · '),
                            style: TextStyle(fontSize: 12.5, color: c.muted)),
                      ]),
                    ),
                    const GwPill('Draft', tone: GwTone.warning),
                  ]),
                ),
            ]),
    );
  }
}

String _initials(String name) {
  final parts = name.trim().split(RegExp(r'\s+')).where((p) => p.isNotEmpty).toList();
  if (parts.isEmpty) return '?';
  return (parts.first[0] + (parts.length > 1 ? parts.last[0] : '')).toUpperCase();
}

class _BranchCard extends StatelessWidget {
  const _BranchCard(this.b);
  final Map<String, dynamic> b;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final k = Map<String, dynamic>.from(b['kpis'] as Map);
    int n(String key) => (k[key] as num?)?.toInt() ?? 0;
    final total = n('total_employees');
    final present = n('present');
    final late = n('late');
    final code = '${b['code'] ?? ''}';
    return GwSection(
      title: '${b['name']}',
      subtitle: '${b['address'] ?? ''}'.trim().isEmpty ? null : '${b['address']}'.split('\n').first,
      trailing: code.isEmpty ? null : GwPill(code),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Row(children: [
          for (final s in [['$total', 'Employees'], ['$present', 'Present'], ['$late', 'Late'], ['${n('absent')}', 'Absent']])
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(s[0], style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w700)),
                Text(s[1], style: TextStyle(fontSize: 12, color: c.muted)),
              ]),
            ),
        ]),
        const SizedBox(height: 14),
        ClipRRect(
          borderRadius: BorderRadius.circular(4),
          child: SizedBox(
            height: 8,
            child: Row(children: [
              if (present - late > 0) Expanded(flex: present - late, child: Container(color: GwTone.success.fg(context))),
              if (late > 0) Expanded(flex: late, child: Container(color: GwTone.warning.fg(context))),
              if (total - present > 0) Expanded(flex: total - present, child: Container(color: c.empty)),
              if (total == 0) Expanded(child: Container(color: c.empty)),
            ]),
          ),
        ),
      ]),
    );
  }
}

class _LatestPunches extends StatelessWidget {
  const _LatestPunches({required this.records, required this.onAll});
  final List<Map<String, dynamic>> records;
  final VoidCallback onAll;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return GwSection(
      title: 'Latest punches',
      trailing: TextButton(onPressed: onAll, child: const Text('Live attendance')),
      child: records.isEmpty
          ? Padding(
              padding: const EdgeInsets.symmetric(vertical: 24),
              child: Center(child: Text('No punches yet today', style: TextStyle(color: c.muted))),
            )
          : Column(children: [
              for (final r in records)
                Container(
                  padding: const EdgeInsets.symmetric(vertical: 10),
                  decoration: BoxDecoration(border: Border(top: BorderSide(color: c.border))),
                  child: Row(children: [
                    CircleAvatar(
                      radius: 18,
                      backgroundColor: c.chip,
                      child: Text(_initials('${r['name'] ?? ''}'),
                          style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: c.text)),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text('${r['name'] ?? ''}', style: const TextStyle(fontWeight: FontWeight.w600)),
                        Text('${r['home_branch'] ?? ''}', style: TextStyle(color: c.muted, fontSize: 12.5)),
                      ]),
                    ),
                    Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
                      Text('${fmtTime(r['punched_in_at'])} – ${fmtTime(r['punched_out_at'])}',
                          style: const TextStyle(fontWeight: FontWeight.w600, fontFeatures: [FontFeature.tabularFigures()])),
                      Text(fmtDate(r['punched_in_at']), style: TextStyle(color: c.muted, fontSize: 12)),
                    ]),
                    const SizedBox(width: 12),
                    r['state'] == 'OPEN'
                        ? const GwPill('Working', tone: GwTone.success, dot: true)
                        : const GwPill('Punched out'),
                  ]),
                ),
            ]),
    );
  }
}
