import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

class DashboardPage extends StatelessWidget {
  const DashboardPage({super.key, required this.session});
  final EafsSession session;

  Future<Map<String, dynamic>> _load() async {
    final api = session.api;
    final results = await Future.wait([
      api.get('/api/v1/admin/dashboard/attendance'),
      api.get('/api/v1/attendance/admin/records', query: {'limit': '12'}),
    ]);
    return {'summary': results[0], 'records': results[1]};
  }

  @override
  Widget build(BuildContext context) {
    final user = session.user!;
    return AsyncView<Map<String, dynamic>>(
      load: _load,
      builder: (context, data, reload) {
        final kpis = Map<String, dynamic>.from((data['summary'] as Map)['kpis'] as Map? ?? {});
        final records = List<Map<String, dynamic>>.from(
            ((data['records'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)));
        return RefreshIndicator(
          onRefresh: reload,
          child: ListView(padding: const EdgeInsets.all(EafsSpace.xxl), children: [
            Row(children: [
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('${greeting(DateTime.now())}, ${user.name.split(' ').first}',
                      style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w700, letterSpacing: -0.3)),
                  const SizedBox(height: 4),
                  Text('${fmtDay(DateTime.now())} · ${user.roleLabel}', style: const TextStyle(color: EafsColors.muted)),
                ]),
              ),
              IconButton(tooltip: 'Refresh', onPressed: reload, icon: const Icon(Icons.refresh)),
            ]),
            const SizedBox(height: EafsSpace.xl),
            LayoutBuilder(builder: (context, c) {
              final columns = c.maxWidth >= 900 ? 4 : 2;
              final cards = [
                _Kpi('Present', '${kpis['present'] ?? 0}', EafsColors.success),
                _Kpi('Late', '${kpis['late'] ?? 0}', EafsColors.warning),
                _Kpi('Absent', '${kpis['absent'] ?? 0}', EafsColors.danger),
                _Kpi('Employees', '${kpis['total_employees'] ?? 0}', EafsColors.primary),
              ];
              return GridView.count(
                crossAxisCount: columns,
                shrinkWrap: true,
                physics: const NeverScrollableScrollPhysics(),
                mainAxisSpacing: 14,
                crossAxisSpacing: 14,
                childAspectRatio: columns == 4 ? 2.2 : 1.7,
                children: cards,
              );
            }),
            const SizedBox(height: EafsSpace.xl),
            EafsCard(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                const Text('Latest punches', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
                const SizedBox(height: EafsSpace.md),
                if (records.isEmpty)
                  const Padding(
                    padding: EdgeInsets.symmetric(vertical: 24),
                    child: Center(child: Text('No punches yet', style: TextStyle(color: EafsColors.muted))),
                  )
                else
                  for (final r in records) _PunchRow(r),
              ]),
            ),
          ]),
        );
      },
    );
  }
}

class _Kpi extends StatelessWidget {
  const _Kpi(this.label, this.value, this.colour);
  final String label;
  final String value;
  final Color colour;

  @override
  Widget build(BuildContext context) {
    return EafsCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisAlignment: MainAxisAlignment.center, children: [
        Row(children: [
          Container(width: 8, height: 8, decoration: BoxDecoration(color: colour, shape: BoxShape.circle)),
          const SizedBox(width: 8),
          Text(label, style: const TextStyle(color: EafsColors.muted, fontWeight: FontWeight.w500)),
        ]),
        const SizedBox(height: 6),
        Text(value, style: const TextStyle(fontSize: 30, fontWeight: FontWeight.w700, letterSpacing: -0.5)),
      ]),
    );
  }
}

class _PunchRow extends StatelessWidget {
  const _PunchRow(this.r);
  final Map<String, dynamic> r;

  @override
  Widget build(BuildContext context) {
    final inAt = parseDate(r['punched_in_at']);
    final start = parseDate(r['shift_start_at']);
    final late = inAt != null && start != null && inAt.isAfter(start);
    final name = '${r['employee_name'] ?? ''}';
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: Row(children: [
        CircleAvatar(
          radius: 18,
          backgroundColor: const Color(0xFFE2E8F0),
          child: Text(name.isEmpty ? '?' : name[0].toUpperCase(),
              style: const TextStyle(color: EafsColors.body, fontWeight: FontWeight.w700)),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(name, style: const TextStyle(fontWeight: FontWeight.w600)),
            Text('${r['employee_code'] ?? ''} · ${r['branch_name'] ?? ''}',
                style: const TextStyle(color: EafsColors.muted, fontSize: 12)),
          ]),
        ),
        Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
          Text('${fmtTime(inAt)} – ${fmtTime(r['punched_out_at'])}', style: const TextStyle(fontWeight: FontWeight.w600)),
          Text(fmtDate(inAt), style: const TextStyle(color: EafsColors.muted, fontSize: 12)),
        ]),
        const SizedBox(width: 12),
        StatusChip(late ? EafsStatus.late : EafsStatus.onTime),
      ]),
    );
  }
}
