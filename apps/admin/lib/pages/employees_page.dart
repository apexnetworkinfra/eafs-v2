import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

import 'employee_detail_page.dart';
import 'live_attendance_page.dart' show liveStatuses, facePill;

class EmployeesPage extends StatefulWidget {
  const EmployeesPage({super.key, required this.session});
  final EafsSession session;

  @override
  State<EmployeesPage> createState() => _EmployeesPageState();
}

class _EmployeesPageState extends State<EmployeesPage> {
  String _query = '';
  int _version = 0;

  Map<String, Map<String, dynamic>> _today = const {};

  Future<List<Map<String, dynamic>>> _load() async {
    final rows = await widget.session.api.get('/api/v1/employees', query: {'q': _query, 'limit': '100'}) as List;
    try {
      final d = await widget.session.api.get('/api/v1/attendance-management/daily', query: {'limit': '100'}) as Map;
      _today = {for (final r in (d['records'] as List)) '${(r as Map)['employee_id']}': Map<String, dynamic>.from(r)};
    } catch (_) {}
    return rows.map((e) => Map<String, dynamic>.from(e as Map)).where((e) => e['role'] == 'EMPLOYEE').toList();
  }

  Future<void> _openEmployee(Map<String, dynamic> e, Future<void> Function() reload) async {
    await Navigator.of(context).push(MaterialPageRoute(builder: (_) => EmployeeDetailPage(session: widget.session, employee: e)));
    reload();
  }

  Widget _table(List<Map<String, dynamic>> rows, Future<void> Function() reload) {
    final c = context.gw;
    return GwTableCard(
      table: DataTable(
        showCheckboxColumn: false,
        columns: const [
          DataColumn(label: Text('Employee')),
          DataColumn(label: Text('Employee ID')),
          DataColumn(label: Text('Branch')),
          DataColumn(label: Text('Today')),
          DataColumn(label: Text('Account')),
          DataColumn(label: Text('')),
        ],
        rows: [
          for (final e in rows)
            DataRow(onSelectChanged: (_) => _openEmployee(e, reload), cells: [
              DataCell(Row(mainAxisSize: MainAxisSize.min, children: [
                GwAvatar('${e['name']}', size: 34),
                const SizedBox(width: EafsSpace.md),
                Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('${e['name']}', style: const TextStyle(fontWeight: FontWeight.w600)),
                  Text('${e['email'] ?? ''}', style: TextStyle(fontSize: 12, color: c.muted)),
                ]),
              ])),
              DataCell(Text('${e['employee_code'] ?? 'Not issued'}')),
              DataCell(Text('${e['branch_name'] ?? ''}')),
              DataCell(Builder(builder: (context) {
                final t = _today['${e['id']}'];
                if (t == null) return Text('—', style: TextStyle(color: c.muted));
                final s = liveStatuses['${t['day_status']}'] ?? ('${t['day_status']}', GwTone.neutral);
                final face = facePill(t);
                return Wrap(spacing: 4, children: [GwPill(s.$1, tone: s.$2), if (face != null) face]);
              })),
              DataCell(e['active'] == true ? const GwPill('Active', tone: GwTone.success) : const GwPill('Inactive', tone: GwTone.neutral)),
              DataCell(Icon(Icons.chevron_right, color: c.muted)),
            ]),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final wide = MediaQuery.sizeOf(context).width >= 900;
    return Column(children: [
      Padding(
        padding: const EdgeInsets.fromLTRB(EafsSpace.xxl, EafsSpace.xxl, EafsSpace.xxl, EafsSpace.md),
        child: Row(children: [
          Expanded(
              child: wide
                  ? const GwHero(eyebrow: 'People', title: 'Employees', subtitle: 'Open an employee for their journey, leave, salary rate, face check and documents.')
                  : const Text('Employees', style: TextStyle(fontSize: 24, fontWeight: FontWeight.w700, letterSpacing: -0.3))),
          const SizedBox(width: EafsSpace.lg),
          SizedBox(
            width: 280,
            child: TextField(
              decoration: const InputDecoration(prefixIcon: Icon(Icons.search), hintText: 'Search name or email'),
              onSubmitted: (v) => setState(() {
                _query = v.trim();
                _version++;
              }),
            ),
          ),
        ]),
      ),
      Expanded(
        child: AsyncView<List<Map<String, dynamic>>>(
          key: ValueKey(_version),
          load: _load,
          builder: (context, rows, reload) {
            if (rows.isEmpty) {
              return const EmptyState(icon: Icons.groups_outlined, title: 'No employees found');
            }
            if (wide) {
              return RefreshIndicator(
                onRefresh: reload,
                child: ListView(padding: const EdgeInsets.fromLTRB(EafsSpace.xxl, 0, EafsSpace.xxl, EafsSpace.xxl), children: [
                  Text('${rows.where((e) => e['active'] == true).length} active · ${rows.length} shown', style: TextStyle(color: context.gw.muted)),
                  const SizedBox(height: EafsSpace.md),
                  _table(rows, reload),
                ]),
              );
            }
            return RefreshIndicator(
              onRefresh: reload,
              child: ListView.separated(
                padding: const EdgeInsets.fromLTRB(EafsSpace.xxl, 0, EafsSpace.xxl, EafsSpace.xxl),
                itemCount: rows.length,
                separatorBuilder: (_, __) => const SizedBox(height: 8),
                itemBuilder: (context, i) {
                  final e = rows[i];
                  final name = '${e['name']}';
                  final active = e['active'] == true;
                  return EafsCard(
                    padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
                    onTap: () async {
                      await Navigator.of(context).push(MaterialPageRoute(
                          builder: (_) => EmployeeDetailPage(session: widget.session, employee: e)));
                      reload();
                    },
                    child: Row(children: [
                      CircleAvatar(
                        backgroundColor: EafsColors.primaryTint,
                        child: Text(name.isEmpty ? '?' : name[0].toUpperCase(),
                            style: const TextStyle(color: EafsColors.primary, fontWeight: FontWeight.w700)),
                      ),
                      const SizedBox(width: 14),
                      Expanded(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text(name, style: const TextStyle(fontWeight: FontWeight.w600)),
                          Text('${e['employee_code'] ?? 'No Employee ID yet'} · ${e['branch_name'] ?? ''}',
                              style: const TextStyle(color: EafsColors.muted, fontSize: 12)),
                        ]),
                      ),
                      if (!active)
                        const StatusChip(EafsStatus.relieved, label: 'Inactive')
                      else
                        const Icon(Icons.chevron_right, color: EafsColors.muted),
                    ]),
                  );
                },
              ),
            );
          },
        ),
      ),
    ]);
  }
}
