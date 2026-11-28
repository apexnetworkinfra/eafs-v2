import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

import 'expense_claims_page.dart';

/// Corrections & Leave. Phone: Approvals inbox (Leave / Corrections). Web: Pending / History,
/// filters, a table with the same actions and a detail drawer with the event log.
class CorrectionsLeavePage extends StatelessWidget {
  const CorrectionsLeavePage({super.key, required this.session, this.onChanged});
  final EafsSession session;
  final VoidCallback? onChanged;

  @override
  Widget build(BuildContext context) => MediaQuery.sizeOf(context).width < 760
      ? ApprovalsInbox(session: session, onChanged: onChanged)
      : _WebModule(session: session, onChanged: onChanged);
}

Future<Map<String, dynamic>> _fetch(EafsApiClient api, String segment, Map<String, String> query) async {
  final path = segment == 'leave' ? '/api/v1/leave/requests' : '/api/v1/corrections';
  return Map<String, dynamic>.from(await api.get(path, query: query) as Map);
}

/// Own request, or HR/Admin leave seen by HR/Admin: only the Manager decides those.
bool _cannotDecide(EafsSession s, Map r) =>
    '${r['employee_id']}' == s.user?.id || (r['employee_role'] != null && r['employee_role'] != 'EMPLOYEE' && !(s.user?.isManager ?? false));

void _openMyLeave(BuildContext context, EafsSession s) => Navigator.of(context).push(MaterialPageRoute(
    builder: (_) => MyLeavePage(api: s.api, userId: s.user?.id ?? '', isManager: s.user?.isManager ?? false)));

List<Map<String, dynamic>> _records(Map data) => (data['records'] as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();

// ------------------------------------------------------------------ phone

class ApprovalsInbox extends StatefulWidget {
  const ApprovalsInbox({super.key, required this.session, this.onChanged});
  final EafsSession session;
  final VoidCallback? onChanged;

  @override
  State<ApprovalsInbox> createState() => _ApprovalsInboxState();
}

class _ApprovalsInboxState extends State<ApprovalsInbox> {
  String _segment = 'leave';
  int _version = 0;
  int _leaveCount = 0;
  int _correctionCount = 0;
  int _expenseCount = 0;

  EafsApiClient get _api => widget.session.api;

  Future<List<Map<String, dynamic>>> _load() async {
    final pending = {'status': 'PENDING', 'limit': '100'};
    final results = await Future.wait([
      _fetch(_api, 'leave', pending),
      _fetch(_api, 'corrections', pending),
      _api.get('/api/v1/expenses', query: pending).then((v) => Map<String, dynamic>.from(v as Map)),
    ]);
    final leave = _records(results[0]);
    final corrections = _records(results[1]);
    final expenses = _records(results[2]);
    if (mounted) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) {
          setState(() {
            _leaveCount = leave.length;
            _correctionCount = corrections.length;
            _expenseCount = expenses.length;
          });
        }
      });
    }
    return switch (_segment) { 'leave' => leave, 'expenses' => expenses, _ => corrections };
  }

  void _done(bool ok) {
    if (!ok) return;
    setState(() => _version++);
    widget.onChanged?.call();
  }

  @override
  Widget build(BuildContext context) {
    return Column(children: [
      Padding(
        padding: const EdgeInsets.fromLTRB(EafsSpace.lg, EafsSpace.sm, EafsSpace.lg, 0),
        child: Align(
          alignment: Alignment.centerRight,
          child: TextButton.icon(
            style: TextButton.styleFrom(minimumSize: const Size(0, kEafsMinTouch)),
            onPressed: () => _openMyLeave(context, widget.session),
            icon: const Icon(Icons.event_note_outlined, size: 18),
            label: const Text('My leave'),
          ),
        ),
      ),
      Padding(
        padding: const EdgeInsets.fromLTRB(EafsSpace.lg, 0, EafsSpace.lg, EafsSpace.sm),
        child: SizedBox(
          width: double.infinity,
          child: SegmentedButton<String>(
            segments: [
              ButtonSegment(value: 'leave', label: Text(_leaveCount > 0 ? 'Leave $_leaveCount' : 'Leave')),
              ButtonSegment(value: 'corrections', label: Text(_correctionCount > 0 ? 'Corrections $_correctionCount' : 'Corrections')),
              ButtonSegment(value: 'expenses', label: Text(_expenseCount > 0 ? 'Expenses $_expenseCount' : 'Expenses')),
            ],
            selected: {_segment},
            onSelectionChanged: (v) => setState(() {
              _segment = v.first;
              _version++;
            }),
          ),
        ),
      ),
      Expanded(
        child: AsyncView<List<Map<String, dynamic>>>(
          key: ValueKey('$_segment$_version'),
          load: _load,
          builder: (context, rows, reload) => RefreshIndicator(
            onRefresh: reload,
            child: rows.isEmpty
                ? ListView(children: [
                    EmptyState(
                        icon: Icons.task_alt,
                        title: 'All caught up',
                        message: switch (_segment) {
                          'leave' => 'No leave requests are waiting.',
                          'expenses' => 'No expense claims are waiting.',
                          _ => 'No attendance corrections are waiting.',
                        }),
                  ])
                : ListView.separated(
                    padding: const EdgeInsets.fromLTRB(EafsSpace.lg, EafsSpace.sm, EafsSpace.lg, EafsSpace.xxl),
                    itemCount: rows.length,
                    separatorBuilder: (_, __) => const SizedBox(height: EafsSpace.md),
                    itemBuilder: (context, i) {
                      final r = rows[i];
                      final own = _cannotDecide(widget.session, r);
                      if (_segment == 'expenses') {
                        final blocked = cannotDecideExpense(widget.session, r);
                        return ExpenseClaimCard(r,
                            showPerson: true,
                            onBill: () => showBill(context, _api, r),
                            onApprove: blocked ? null : () async => _done(await decideExpense(context, _api, r, true)),
                            onReject: blocked ? null : () async => _done(await decideExpense(context, _api, r, false)));
                      }
                      if (_segment == 'leave') {
                        return LeaveApprovalCard(r,
                            onApprove: own ? null : () async => _done(await decideLeave(context, _api, r, 'approve')),
                            onReject: own ? null : () async => _done(await decideLeave(context, _api, r, 'reject')));
                      }
                      return CorrectionApprovalCard(r,
                          onApprove: () async => _done(await decideCorrection(context, _api, r, true)),
                          onReject: () async => _done(await decideCorrection(context, _api, r, false)));
                    },
                  ),
          ),
        ),
      ),
    ]);
  }
}

// ------------------------------------------------------------------ web

class _WebModule extends StatefulWidget {
  const _WebModule({required this.session, this.onChanged});
  final EafsSession session;
  final VoidCallback? onChanged;

  @override
  State<_WebModule> createState() => _WebModuleState();
}

class _WebModuleState extends State<_WebModule> {
  final _scaffold = GlobalKey<ScaffoldState>();
  final _search = TextEditingController();
  bool _history = false;
  String _segment = 'leave';
  String _type = '';
  String _status = '';
  String _branch = '';
  DateTimeRange? _range;
  int _version = 0;
  Map<String, dynamic>? _selected;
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

  Future<List<Map<String, dynamic>>> _load() async {
    final q = <String, String>{
      'limit': '100',
      'status': _history ? _status : 'PENDING',
      'q': _search.text.trim(),
      'branch_id': _branch,
      if (_range != null) 'start': isoDate(_range!.start),
      if (_range != null) 'end': isoDate(_range!.end),
      if (_segment == 'leave') 'kind': _type,
    };
    var rows = _records(await _fetch(_api, _segment, q));
    if (_history && _status.isEmpty) rows = rows.where((r) => r['status'] != 'PENDING').toList();
    if (_segment == 'corrections' && _type.isNotEmpty) rows = rows.where((r) => r['issue_type'] == _type).toList();
    return rows;
  }

  void _reload() => setState(() => _version++);

  void _done(bool ok) {
    if (!ok) return;
    _scaffold.currentState?.closeEndDrawer();
    _reload();
    widget.onChanged?.call();
  }

  Future<void> _act(Map<String, dynamic> r, String action) async {
    if (_segment == 'leave') {
      _done(await decideLeave(context, _api, r, action));
    } else {
      _done(await decideCorrection(context, _api, r, action == 'approve'));
    }
  }

  void _open(Map<String, dynamic> r) {
    setState(() => _selected = r);
    _scaffold.currentState?.openEndDrawer();
  }

  Widget _filters() {
    final types = _segment == 'leave' ? leaveKindNames : correctionIssues;
    final statuses = _segment == 'leave' ? const ['APPROVED', 'REJECTED', 'CANCELLED'] : const ['APPROVED', 'REJECTED'];
    return Wrap(spacing: EafsSpace.md, runSpacing: EafsSpace.md, crossAxisAlignment: WrapCrossAlignment.center, children: [
      SegmentedButton<String>(
        segments: const [
          ButtonSegment(value: 'leave', label: Text('Leave'), icon: Icon(Icons.event_note_outlined)),
          ButtonSegment(value: 'corrections', label: Text('Corrections'), icon: Icon(Icons.history_outlined)),
        ],
        selected: {_segment},
        onSelectionChanged: (v) => setState(() {
          _segment = v.first;
          _type = '';
          _status = '';
          _version++;
        }),
      ),
      if (_manager)
        _Drop(
          label: 'Branch',
          value: _branch,
          items: {'': 'All branches', for (final b in _branches) '${b['id']}': '${b['name']}'},
          onChanged: (v) => setState(() {
            _branch = v;
            _version++;
          }),
        ),
      _Drop(
        label: 'Type',
        value: _type,
        items: {'': 'All types', ...types},
        onChanged: (v) => setState(() {
          _type = v;
          _version++;
        }),
      ),
      if (_history)
        _Drop(
          label: 'Status',
          value: _status,
          items: {'': 'All decided', for (final s in statuses) s: statusLabel(s)},
          onChanged: (v) => setState(() {
            _status = v;
            _version++;
          }),
        ),
      OutlinedButton.icon(
        style: OutlinedButton.styleFrom(minimumSize: const Size(0, kEafsMinTouch)),
        onPressed: () async {
          final now = DateTime.now();
          final r = await showDateRangePicker(
              context: context, firstDate: DateTime(now.year - 2), lastDate: DateTime(now.year + 1, 12, 31), initialDateRange: _range);
          if (r != null) setState(() {
            _range = r;
            _version++;
          });
        },
        icon: const Icon(Icons.date_range_outlined, size: 18),
        label: Text(_range == null ? 'Any dates' : '${fmtDate(_range!.start)} – ${fmtDate(_range!.end)}'),
      ),
      if (_range != null)
        IconButton(tooltip: 'Clear dates', onPressed: () => setState(() {
              _range = null;
              _version++;
            }), icon: const Icon(Icons.clear)),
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
    ]);
  }

  Widget _table(List<Map<String, dynamic>> rows) {
    final c = context.gw;
    final leave = _segment == 'leave';
    if (rows.isEmpty) {
      return EmptyState(icon: Icons.task_alt, title: _history ? 'Nothing found' : 'All caught up', message: _history ? 'Try other filters.' : 'No requests are waiting.');
    }
    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: DataTable(
        showCheckboxColumn: false,
        headingTextStyle: TextStyle(fontWeight: FontWeight.w600, color: c.muted, fontSize: 12.5),
        columns: [
          const DataColumn(label: Text('Employee')),
          const DataColumn(label: Text('Branch')),
          const DataColumn(label: Text('Type')),
          DataColumn(label: Text(leave ? 'Dates' : 'Date')),
          if (leave) const DataColumn(label: Text('Days')),
          if (leave && !_history) const DataColumn(label: Text('Balance after')),
          const DataColumn(label: Text('Status')),
          const DataColumn(label: Text('Actions')),
        ],
        rows: [
          for (final r in rows)
            DataRow(
              onSelectChanged: (_) => _open(r),
              cells: [
                DataCell(Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('${r['employee_name'] ?? ''}', style: const TextStyle(fontWeight: FontWeight.w600)),
                  Text('${r['employee_code'] ?? ''}', style: TextStyle(fontSize: 12, color: c.muted)),
                ])),
                DataCell(Text('${r['branch_name'] ?? ''}')),
                DataCell(leave
                    ? GwPill('${r['kind']}', tone: leaveKindTones['${r['kind']}'] ?? GwTone.info)
                    : Text(correctionIssues['${r['issue_type']}'] ?? '${r['issue_type']}')),
                DataCell(Text(leave ? leaveSpan(r) : fmtDate(r['attendance_date']))),
                if (leave) DataCell(Text(fmtDays(r['days']))),
                if (leave && !_history) DataCell(Text(r['balance_after'] == null ? '—' : '${fmtDays(r['balance_after']).split(' ').first} ${r['kind']}')),
                DataCell(GwPill(statusLabel('${r['status']}'), tone: statusTone('${r['status']}'))),
                DataCell(_rowActions(r)),
              ],
            ),
        ],
      ),
    );
  }

  Widget _rowActions(Map<String, dynamic> r) {
    final status = '${r['status']}';
    if ('${r['employee_id']}' == widget.session.user?.id) return const Text('Your own request');
    if (_cannotDecide(widget.session, r)) return const Text('Manager decides');
    return Row(mainAxisSize: MainAxisSize.min, children: [
      if (status == 'PENDING') ...[
        IconButton(tooltip: 'Approve', color: GwTone.success.fg(context), onPressed: () => _act(r, 'approve'), icon: const Icon(Icons.check_circle_outline)),
        IconButton(tooltip: 'Reject', color: GwTone.danger.fg(context), onPressed: () => _act(r, 'reject'), icon: const Icon(Icons.cancel_outlined)),
      ],
      if (_segment == 'leave' && status == 'APPROVED')
        IconButton(tooltip: 'Cancel approved leave', onPressed: () => _act(r, 'cancel'), icon: const Icon(Icons.event_busy_outlined)),
      IconButton(tooltip: 'Details', onPressed: () => _open(r), icon: const Icon(Icons.chevron_right)),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      key: _scaffold,
      backgroundColor: context.gw.page,
      endDrawer: _selected == null
          ? null
          : Drawer(
              width: 420,
              child: _Detail(
                key: ValueKey(_selected!['id']),
                api: _api,
                segment: _segment,
                request: _selected!,
                actions: _rowActions(_selected!),
              ),
            ),
      body: ListView(padding: const EdgeInsets.all(EafsSpace.xxl), children: [
        GwHero(
          eyebrow: 'Corrections & Leave',
          title: _history ? 'Decision history' : 'Waiting for a decision',
          subtitle: 'Leave requests and attendance corrections, with their full history.',
          actions: [
            OutlinedButton.icon(
              style: OutlinedButton.styleFrom(minimumSize: const Size(0, kEafsMinTouch)),
              onPressed: () => _openMyLeave(context, widget.session),
              icon: const Icon(Icons.event_note_outlined, size: 18),
              label: const Text('My leave'),
            ),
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
        _filters(),
        const SizedBox(height: EafsSpace.lg),
        EafsCard(
          padding: EdgeInsets.zero,
          child: AsyncView<List<Map<String, dynamic>>>(
            key: ValueKey('$_segment$_history$_version'),
            load: _load,
            builder: (context, rows, _) => _table(rows),
          ),
        ),
      ]),
    );
  }
}

class _Drop extends StatelessWidget {
  const _Drop({required this.label, required this.value, required this.items, required this.onChanged});
  final String label;
  final String value;
  final Map<String, String> items;
  final ValueChanged<String> onChanged;

  @override
  Widget build(BuildContext context) => SizedBox(
        width: 200,
        child: DropdownButtonFormField<String>(
          key: ValueKey('$label$value${items.length}'),
          initialValue: items.containsKey(value) ? value : '',
          isExpanded: true,
          decoration: InputDecoration(labelText: label, isDense: true),
          items: [for (final e in items.entries) DropdownMenuItem(value: e.key, child: Text(e.value, overflow: TextOverflow.ellipsis))],
          onChanged: (v) => onChanged(v ?? ''),
        ),
      );
}

/// Drawer: the request and its event log.
class _Detail extends StatelessWidget {
  const _Detail({super.key, required this.api, required this.segment, required this.request, required this.actions});
  final EafsApiClient api;
  final String segment;
  final Map<String, dynamic> request;
  final Widget actions;

  Future<List<Map<String, dynamic>>> _events() async {
    if (segment == 'leave') {
      final d = await api.get('/api/v1/leave/requests/${request['id']}') as Map;
      return ((d['events'] as List?) ?? const []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    }
    final d = await api.get('/api/v1/corrections/${request['id']}') as Map;
    return ((d['history'] as List?) ?? const [])
        .map((e) => Map<String, dynamic>.from(e as Map))
        .map((e) => {
              'kind': e['event'],
              'actor_name': e['actor_role'] == 'EMPLOYEE' ? request['employee_name'] : statusLabel('${e['actor_role']}'.replaceAll('LOCATION_ADMIN', 'HR/ADMIN')),
              'note': (e['detail'] is Map ? (e['detail']['reason'] ?? e['detail']['explanation']) : null) ?? '',
              'created_at': e['created_at'],
            })
        .toList();
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return SafeArea(
      child: ListView(padding: const EdgeInsets.all(EafsSpace.xl), children: [
        Row(children: [
          const Expanded(child: Text('Request details', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700))),
          IconButton(tooltip: 'Close', onPressed: () => Navigator.of(context).pop(), icon: const Icon(Icons.close)),
        ]),
        const SizedBox(height: EafsSpace.md),
        if (segment == 'leave') LeaveApprovalCard(request) else CorrectionApprovalCard(request),
        const SizedBox(height: EafsSpace.md),
        Align(alignment: Alignment.centerLeft, child: actions),
        const SizedBox(height: EafsSpace.lg),
        const Text('Event log', style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
        const SizedBox(height: EafsSpace.sm),
        AsyncView<List<Map<String, dynamic>>>(
          load: _events,
          builder: (context, events, _) => Column(children: [
            for (final e in events)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: GwIconTile(Icons.circle_outlined, tone: statusTone('${e['kind']}' == 'SUBMITTED' ? 'PENDING' : '${e['kind']}'), size: 32),
                title: Text('${statusLabel('${e['kind']}')} · ${e['actor_name'] ?? ''}', style: const TextStyle(fontWeight: FontWeight.w600)),
                subtitle: Text([fmtDate(e['created_at']) + ' ' + fmtTime(e['created_at']), if ('${e['note'] ?? ''}'.isNotEmpty) '${e['note']}'].join('\n'),
                    style: TextStyle(color: c.muted)),
              ),
          ]),
        ),
      ]),
    );
  }
}
