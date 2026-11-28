import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

/// Expense Claims (web): Pending / History, filters, table, bill preview and decisions.
/// HR/Admin sees their own branch; only the Manager decides HR/Admin claims.
class ExpenseClaimsPage extends StatefulWidget {
  const ExpenseClaimsPage({super.key, required this.session, this.onChanged});
  final EafsSession session;
  final VoidCallback? onChanged;

  @override
  State<ExpenseClaimsPage> createState() => _ExpenseClaimsPageState();
}

bool cannotDecideExpense(EafsSession s, Map r) =>
    '${r['employee_id']}' == s.user?.id || (r['employee_role'] != null && r['employee_role'] != 'EMPLOYEE' && !(s.user?.isManager ?? false));

class _ExpenseClaimsPageState extends State<ExpenseClaimsPage> {
  final _search = TextEditingController();
  bool _history = false;
  String _category = '';
  String _status = '';
  String _branch = '';
  DateTimeRange? _range;
  int _version = 0;
  List<Map<String, dynamic>> _branches = const [];

  EafsApiClient get _api => widget.session.api;
  bool get _manager => widget.session.user?.isManager ?? false;

  @override
  void initState() {
    super.initState();
    if (_manager) {
      _api.get('/api/v1/branches').then((v) {
        if (mounted) setState(() => _branches = (v as List).map((e) => Map<String, dynamic>.from(e as Map)).toList());
      }, onError: (_) {});
    }
  }

  Future<Map<String, dynamic>> _load() async => Map<String, dynamic>.from(await _api.get('/api/v1/expenses', query: {
        'limit': '100',
        'status': _history ? _status : 'PENDING',
        'category': _category,
        'branch_id': _branch,
        'q': _search.text.trim(),
        if (_range != null) 'start': isoDate(_range!.start),
        if (_range != null) 'end': isoDate(_range!.end),
      }) as Map);

  void _reload() => setState(() => _version++);

  Future<void> _decide(Map r, bool approve) async {
    if (await decideExpense(context, _api, r, approve)) {
      _reload();
      widget.onChanged?.call();
    }
  }

  Widget _drop(String label, String value, Map<String, String> items, ValueChanged<String> onChanged) => SizedBox(
        width: 190,
        child: DropdownButtonFormField<String>(
          key: ValueKey('$label$value${items.length}'),
          initialValue: items.containsKey(value) ? value : '',
          isExpanded: true,
          decoration: InputDecoration(labelText: label, isDense: true),
          items: [for (final e in items.entries) DropdownMenuItem(value: e.key, child: Text(e.value, overflow: TextOverflow.ellipsis))],
          onChanged: (v) => onChanged(v ?? ''),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return AsyncView<Map<String, dynamic>>(
      key: ValueKey('$_history$_version'),
      load: _load,
      builder: (context, data, reload) {
        var rows = ((data['records'] as List?) ?? const []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
        if (_history && _status.isEmpty) rows = rows.where((r) => r['status'] != 'PENDING').toList();
        final total = rows.fold<num>(0, (s, r) => s + toNum(r['amount']));
        return RefreshIndicator(
          onRefresh: reload,
          child: ListView(padding: const EdgeInsets.all(EafsSpace.xxl), children: [
            GwHero(
              eyebrow: 'Expense Claims',
              title: '${data['pending_count'] ?? 0} claims waiting',
              subtitle: 'Approved claims are paid with that month’s salary. A Paid month locks its claims.',
              stats: [
                GwHeroStat(inr(data['pending_amount']), 'pending', tone: GwTone.warning),
                GwHeroStat('${rows.where((r) => r['over_limit'] == true).length}', 'over monthly limit', tone: GwTone.danger),
                GwHeroStat(inr(total), _history ? 'shown' : 'in this list'),
              ],
            ),
            const SizedBox(height: EafsSpace.lg),
            Row(children: [
              ChoiceChip(label: const Text('Pending'), selected: !_history, onSelected: (_) => setState(() {
                    _history = false;
                    _version++;
                  })),
              const SizedBox(width: EafsSpace.sm),
              ChoiceChip(label: const Text('History'), selected: _history, onSelected: (_) => setState(() {
                    _history = true;
                    _version++;
                  })),
            ]),
            const SizedBox(height: EafsSpace.lg),
            Wrap(spacing: EafsSpace.md, runSpacing: EafsSpace.md, crossAxisAlignment: WrapCrossAlignment.center, children: [
              if (_manager)
                _drop('Branch', _branch, {'': 'All branches', for (final b in _branches) '${b['id']}': '${b['name']}'}, (v) => setState(() {
                      _branch = v;
                      _version++;
                    })),
              _drop('Category', _category, {'': 'All categories', ...expenseCategories}, (v) => setState(() {
                    _category = v;
                    _version++;
                  })),
              if (_history)
                _drop('Status', _status, const {'': 'All decided', 'APPROVED': 'Approved', 'REJECTED': 'Rejected', 'CANCELLED': 'Cancelled'}, (v) => setState(() {
                      _status = v;
                      _version++;
                    })),
              OutlinedButton.icon(
                style: OutlinedButton.styleFrom(minimumSize: const Size(0, kEafsMinTouch)),
                onPressed: () async {
                  final now = DateTime.now();
                  final r = await showDateRangePicker(context: context, firstDate: DateTime(now.year - 2), lastDate: now, initialDateRange: _range);
                  if (r != null) setState(() {
                    _range = r;
                    _version++;
                  });
                },
                icon: const Icon(Icons.date_range_outlined, size: 18),
                label: Text(_range == null ? 'Any dates' : '${fmtDate(_range!.start)} – ${fmtDate(_range!.end)}'),
              ),
              SizedBox(
                width: 240,
                child: TextField(
                  controller: _search,
                  onSubmitted: (_) => _reload(),
                  decoration: InputDecoration(
                    isDense: true,
                    prefixIcon: const Icon(Icons.search),
                    hintText: 'Name or Employee ID',
                    suffixIcon: IconButton(tooltip: 'Search', onPressed: _reload, icon: const Icon(Icons.arrow_forward)),
                  ),
                ),
              ),
            ]),
            const SizedBox(height: EafsSpace.lg),
            if (rows.isEmpty)
              EmptyState(icon: Icons.task_alt, title: _history ? 'Nothing found' : 'All caught up', message: _history ? 'Try other filters.' : 'No claims are waiting.')
            else
              GwTableCard(
                table: DataTable(
                  showCheckboxColumn: false,
                  columns: const [
                    DataColumn(label: Text('Employee')),
                    DataColumn(label: Text('Branch')),
                    DataColumn(label: Text('Date')),
                    DataColumn(label: Text('Category')),
                    DataColumn(label: Text('Amount'), numeric: true),
                    DataColumn(label: Text('Note')),
                    DataColumn(label: Text('Status')),
                    DataColumn(label: Text('Actions')),
                  ],
                  rows: [
                    for (final r in rows)
                      DataRow(cells: [
                        DataCell(Row(mainAxisSize: MainAxisSize.min, children: [
                          GwAvatar('${r['employee_name'] ?? ''}', size: 32),
                          const SizedBox(width: EafsSpace.sm),
                          Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.start, children: [
                            Text('${r['employee_name'] ?? ''}', style: const TextStyle(fontWeight: FontWeight.w600)),
                            Text('${r['employee_code'] ?? ''}', style: TextStyle(fontSize: 12, color: c.muted)),
                          ]),
                        ])),
                        DataCell(Text('${r['branch_name'] ?? ''}')),
                        DataCell(Text(fmtDate(r['claim_date']))),
                        DataCell(GwPill(expenseCategories['${r['category']}'] ?? '${r['category']}', tone: GwTone.info)),
                        DataCell(Row(mainAxisSize: MainAxisSize.min, children: [
                          if (r['over_limit'] == true)
                            Tooltip(message: 'Above the monthly limit', child: Icon(Icons.warning_amber_rounded, size: 16, color: GwTone.warning.fg(context))),
                          const SizedBox(width: EafsSpace.xs),
                          Text(inr(r['amount']), style: const TextStyle(fontWeight: FontWeight.w600)),
                        ])),
                        DataCell(SizedBox(width: 220, child: Text('${r['note'] ?? ''}', maxLines: 2, overflow: TextOverflow.ellipsis))),
                        DataCell(GwPill(statusLabel('${r['status']}'), tone: statusTone('${r['status']}'))),
                        DataCell(Row(mainAxisSize: MainAxisSize.min, children: [
                          IconButton(tooltip: 'View bill', onPressed: () => showBill(context, _api, r), icon: const Icon(Icons.receipt_outlined)),
                          if (r['status'] == 'PENDING' && !cannotDecideExpense(widget.session, r)) ...[
                            IconButton(tooltip: 'Approve', color: GwTone.success.fg(context), onPressed: () => _decide(r, true), icon: const Icon(Icons.check_circle_outline)),
                            IconButton(tooltip: 'Reject', color: GwTone.danger.fg(context), onPressed: () => _decide(r, false), icon: const Icon(Icons.cancel_outlined)),
                          ] else if (r['status'] == 'PENDING')
                            Text('Manager decides', style: TextStyle(fontSize: 12, color: c.muted)),
                        ])),
                      ]),
                  ],
                ),
              ),
          ]),
        );
      },
    );
  }
}
