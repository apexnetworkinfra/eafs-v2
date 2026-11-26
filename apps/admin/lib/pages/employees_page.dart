import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

import 'employee_detail_page.dart';

class EmployeesPage extends StatefulWidget {
  const EmployeesPage({super.key, required this.session});
  final EafsSession session;

  @override
  State<EmployeesPage> createState() => _EmployeesPageState();
}

class _EmployeesPageState extends State<EmployeesPage> {
  String _query = '';
  int _version = 0;

  Future<List<Map<String, dynamic>>> _load() async {
    final rows = await widget.session.api.get('/api/v1/employees', query: {'q': _query, 'limit': '100'}) as List;
    return rows.map((e) => Map<String, dynamic>.from(e as Map)).where((e) => e['role'] == 'EMPLOYEE').toList();
  }

  @override
  Widget build(BuildContext context) {
    return Column(children: [
      Padding(
        padding: const EdgeInsets.fromLTRB(EafsSpace.xxl, EafsSpace.xxl, EafsSpace.xxl, EafsSpace.md),
        child: Row(children: [
          const Expanded(
              child: Text('Employees', style: TextStyle(fontSize: 24, fontWeight: FontWeight.w700, letterSpacing: -0.3))),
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
