import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

/// Salary (Manager only): monthly run from attendance + approved leave + LOP, review, approve,
/// mark Paid (locks the month and tells the employee their payslip is ready), payslip PDFs.
class SalaryPage extends StatefulWidget {
  const SalaryPage({super.key, required this.session});
  final EafsSession session;

  @override
  State<SalaryPage> createState() => _SalaryPageState();
}

const _tabs = ['ATTENTION', 'READY', 'APPROVED', 'PAID'];
const _tabNames = {'ATTENTION': 'Needs attention', 'READY': 'Ready', 'APPROVED': 'Approved', 'PAID': 'Paid'};

String _bucket(Map r) {
  if (r['status'] == 'PAID') return 'PAID';
  if (r['status'] == 'APPROVED') return 'APPROVED';
  return ((r['issues'] as List?) ?? const []).isNotEmpty || r['final_amount'] == null ? 'ATTENTION' : 'READY';
}

String rupees(dynamic v) {
  if (v == null) return '—';
  final n = toNum(v);
  final whole = n.truncate().abs().toString();
  // Indian grouping: 6,12,400
  final last3 = whole.length > 3 ? whole.substring(whole.length - 3) : whole;
  var rest = whole.length > 3 ? whole.substring(0, whole.length - 3) : '';
  final parts = <String>[];
  while (rest.length > 2) {
    parts.insert(0, rest.substring(rest.length - 2));
    rest = rest.substring(0, rest.length - 2);
  }
  if (rest.isNotEmpty) parts.insert(0, rest);
  final paise = ((n.abs() - n.truncate().abs()) * 100).round();
  return '${n < 0 ? '−' : ''}₹ ${[...parts, last3].join(',')}${paise > 0 ? '.${two(paise)}' : ''}';
}

class _SalaryPageState extends State<SalaryPage> {
  late DateTime _month = DateTime(DateTime.now().year, DateTime.now().month - 1);
  String _branch = '';
  String _tab = 'ATTENTION';
  int _version = 0;
  bool _busy = false;
  final Set<String> _selected = {};
  List<Map<String, dynamic>> _branches = const [];

  EafsApiClient get _api => widget.session.api;
  String get _period => isoDate(_month);

  @override
  void initState() {
    super.initState();
    _api.get('/api/v1/branches').then((v) {
      if (mounted) setState(() => _branches = (v as List).map((e) => Map<String, dynamic>.from(e as Map)).toList());
    }, onError: (_) {});
  }

  Future<Map<String, dynamic>> _load() async =>
      Map<String, dynamic>.from(await _api.get('/api/v1/payroll', query: {'period': _period, 'branch_id': _branch, 'summary': 'true'}) as Map);

  void _reload() => setState(() {
        _selected.clear();
        _version++;
      });

  Future<void> _busyRun(Future<void> Function() action) async {
    setState(() => _busy = true);
    try {
      await action();
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _run() => _busyRun(() async {
        final rows = await _api.post('/api/v1/payroll/generate', {'period': _period, if (_branch.isNotEmpty) 'branch_id': _branch}) as List;
        if (mounted) showMessage(context, 'Salary run ready for ${fmtMonth(_month)}: ${rows.length} employees');
        _reload();
      });

  Future<void> _bulk(List<Map<String, dynamic>> rows, String action) async {
    var reference = '';
    if (action == 'paid') {
      final r = await askPayment(context, rows.length);
      if (r == null) return;
      reference = r;
    }
    await _busyRun(() async {
      final res = await _api.post('/api/v1/payroll/bulk', {
        'operation_key': newRequestKey(),
        'action': action,
        'items': [for (final r in rows) {'id': r['id'], 'revision': r['revision']}],
        'confirm_payment': action == 'paid',
        'payment_reference': reference,
      }) as Map;
      final results = (res['results'] as List).cast<Map>();
      final ok = results.where((r) => r['status'] == 'SUCCESS').length;
      final failed = results.length - ok;
      if (mounted) {
        showMessage(context, '$ok ${action == 'paid' ? 'marked Paid' : 'approved'}${failed > 0 ? ' · $failed need review' : ''}', error: failed > 0);
      }
      _reload();
    });
  }

  Future<void> _pdf() => _busyRun(() async {
        final bytes = await _api.getBytes('/api/v1/payroll/exports/monthly.pdf', query: {'period': _period, 'branch_id': _branch});
        await saveAndOpen(bytes, 'salary-${_period.substring(0, 7)}.pdf');
      });

  Future<void> _open(Map<String, dynamic> r) async {
    await Navigator.of(context).push(MaterialPageRoute(builder: (_) => SalaryReviewPage(api: _api, id: '${r['id']}')));
    _reload();
  }

  Widget _toolbar() => Wrap(spacing: EafsSpace.md, runSpacing: EafsSpace.md, crossAxisAlignment: WrapCrossAlignment.center, children: [
        Row(mainAxisSize: MainAxisSize.min, children: [
          IconButton(tooltip: 'Previous month', onPressed: () => setState(() {
                _month = DateTime(_month.year, _month.month - 1);
                _reload();
              }), icon: const Icon(Icons.chevron_left)),
          Text(fmtMonth(_month), style: const TextStyle(fontWeight: FontWeight.w700)),
          IconButton(tooltip: 'Next month', onPressed: () => setState(() {
                _month = DateTime(_month.year, _month.month + 1);
                _reload();
              }), icon: const Icon(Icons.chevron_right)),
        ]),
        SizedBox(
          width: 200,
          child: DropdownButtonFormField<String>(
            key: ValueKey('b$_branch${_branches.length}'),
            initialValue: _branch,
            isExpanded: true,
            decoration: const InputDecoration(labelText: 'Branch', isDense: true),
            items: [
              const DropdownMenuItem(value: '', child: Text('All branches')),
              for (final b in _branches) DropdownMenuItem(value: '${b['id']}', child: Text('${b['name']}', overflow: TextOverflow.ellipsis)),
            ],
            onChanged: (v) => setState(() {
              _branch = v ?? '';
              _reload();
            }),
          ),
        ),
        FilledButton.icon(
          style: FilledButton.styleFrom(minimumSize: const Size(0, kEafsMinTouch)),
          onPressed: _busy ? null : _run,
          icon: const Icon(Icons.play_arrow_rounded),
          label: const Text('Run salary for month'),
        ),
        OutlinedButton.icon(
          style: OutlinedButton.styleFrom(minimumSize: const Size(0, kEafsMinTouch)),
          onPressed: _busy ? null : _pdf,
          icon: const Icon(Icons.picture_as_pdf_outlined),
          label: const Text('Monthly PDF'),
        ),
      ]);

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final wide = MediaQuery.sizeOf(context).width >= 760;
    return AsyncView<Map<String, dynamic>>(
      key: ValueKey('$_period$_branch$_version'),
      load: _load,
      builder: (context, data, reload) {
        final all = ((data['records'] as List?) ?? const []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
        final totals = Map<String, dynamic>.from((data['totals'] as Map?) ?? const {});
        final rows = all.where((r) => _bucket(r) == _tab).toList();
        final picked = rows.where((r) => _selected.contains('${r['id']}')).toList();
        final count = {for (final t in _tabs) t: all.where((r) => _bucket(r) == t).length};
        return RefreshIndicator(
          onRefresh: reload,
          child: ListView(padding: EdgeInsets.all(wide ? EafsSpace.xxl : EafsSpace.lg), children: [
            _toolbar(),
            const SizedBox(height: EafsSpace.md),
            GwHero(
              eyebrow: 'Salary · ${fmtMonth(_month)}',
              title: all.isEmpty ? 'No salary run yet' : '${rupees(totals['amount'])} payable',
              subtitle: all.isEmpty
                  ? 'Tap Run salary for month. It uses attendance, approved leave (paid), LOP (unpaid) and approved expense claims.'
                  : '${totals['employees']} employees · reimbursements ${rupees(totals['reimbursement'])}',
              stats: [
                GwHeroStat('${count['ATTENTION']}', 'need attention', tone: GwTone.warning),
                GwHeroStat('${count['READY']}', 'ready', tone: GwTone.info),
                GwHeroStat('${count['APPROVED']}', 'approved', tone: GwTone.brand),
                GwHeroStat('${count['PAID']}', 'paid', tone: GwTone.success),
              ],
            ),
            const SizedBox(height: EafsSpace.lg),
            Wrap(spacing: EafsSpace.sm, runSpacing: EafsSpace.sm, children: [
              for (final t in _tabs)
                ChoiceChip(
                  label: Text('${_tabNames[t]} ${count[t]}'),
                  selected: _tab == t,
                  onSelected: (_) => setState(() {
                    _tab = t;
                    _selected.clear();
                  }),
                ),
            ]),
            if (_tab == 'READY' || _tab == 'APPROVED') ...[
              const SizedBox(height: EafsSpace.md),
              Wrap(spacing: EafsSpace.sm, runSpacing: EafsSpace.sm, crossAxisAlignment: WrapCrossAlignment.center, children: [
                TextButton(
                    onPressed: () => setState(() => picked.length == rows.length ? _selected.clear() : _selected.addAll(rows.map((r) => '${r['id']}'))),
                    child: Text(picked.length == rows.length && rows.isNotEmpty ? 'Clear selection' : 'Select all')),
                if (_tab == 'READY')
                  FilledButton(onPressed: picked.isEmpty || _busy ? null : () => _bulk(picked, 'approve'), child: Text('Approve selected (${picked.length})')),
                if (_tab == 'APPROVED')
                  FilledButton(onPressed: picked.isEmpty || _busy ? null : () => _bulk(picked, 'paid'), child: Text('Mark Paid… (${picked.length})')),
              ]),
            ],
            const SizedBox(height: EafsSpace.md),
            if (rows.isEmpty)
              EafsCard(child: Text('Nothing in ${_tabNames[_tab]}.', style: TextStyle(color: c.muted)))
            else if (wide)
              GwTableCard(table: _table(rows))
            else
              for (final r in rows)
                Padding(padding: const EdgeInsets.only(bottom: EafsSpace.sm + 2), child: _card(r)),
          ]),
        );
      },
    );
  }

  bool _selectable(Map r) => _tab == 'READY' || _tab == 'APPROVED';

  Widget _table(List<Map<String, dynamic>> rows) => DataTable(
          showCheckboxColumn: _selectable(rows.first),
          columns: const [
            DataColumn(label: Text('Employee')),
            DataColumn(label: Text('Branch')),
            DataColumn(label: Text('Days'), numeric: true),
            DataColumn(label: Text('Leave'), numeric: true),
            DataColumn(label: Text('LOP'), numeric: true),
            DataColumn(label: Text('Late'), numeric: true),
            DataColumn(label: Text('Reimburse'), numeric: true),
            DataColumn(label: Text('Payable'), numeric: true),
            DataColumn(label: Text('Status')),
          ],
          rows: [
            for (final r in rows)
              DataRow(
                selected: _selected.contains('${r['id']}'),
                onSelectChanged: _selectable(r)
                    ? (v) => setState(() => v == true ? _selected.add('${r['id']}') : _selected.remove('${r['id']}'))
                    : (_) => _open(r),
                cells: [
                  DataCell(Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('${r['name'] ?? ''}', style: const TextStyle(fontWeight: FontWeight.w600)),
                    Text('${r['employee_code'] ?? ''}', style: TextStyle(fontSize: 12, color: context.gw.muted)),
                  ]), onTap: () => _open(r)),
                  DataCell(Text('${r['branch_name'] ?? ''}')),
                  DataCell(Text('${toNum(r['full_days']) + toNum(r['half_days']) / 2}'.replaceAll('.0', ''))),
                  DataCell(Text(fmtDays(r['paid_leave_days']).split(' ').first)),
                  DataCell(Text(fmtDays(r['lop_days']).split(' ').first)),
                  DataCell(Text('${r['late_days'] ?? 0}')),
                  DataCell(Text(toNum(r['reimbursement']) > 0 ? rupees(r['reimbursement']) : '—')),
                  DataCell(Text(rupees(r['final_amount']), style: const TextStyle(fontWeight: FontWeight.w600))),
                  DataCell(_status(r), onTap: () => _open(r)),
                ],
              ),
          ],
      );

  Widget _status(Map r) {
    final b = _bucket(r);
    return GwPill(_tabNames[b] ?? b,
        tone: switch (b) { 'PAID' => GwTone.success, 'APPROVED' => GwTone.brand, 'READY' => GwTone.info, _ => GwTone.warning });
  }

  Widget _card(Map<String, dynamic> r) {
    final c = context.gw;
    final selectable = _selectable(r);
    return EafsCard(
      onTap: () => _open(r),
      child: Row(children: [
        if (selectable)
          Checkbox(
              value: _selected.contains('${r['id']}'),
              onChanged: (v) => setState(() => v == true ? _selected.add('${r['id']}') : _selected.remove('${r['id']}'))),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('${r['name'] ?? ''}', style: const TextStyle(fontWeight: FontWeight.w700)),
            Text('${r['employee_code'] ?? ''} · ${r['branch_name'] ?? ''}', style: TextStyle(fontSize: 12, color: c.muted)),
            const SizedBox(height: EafsSpace.xs),
            Text('Leave ${fmtDays(r['paid_leave_days']).split(' ').first} · LOP ${fmtDays(r['lop_days']).split(' ').first} · Late ${r['late_days'] ?? 0}',
                style: TextStyle(fontSize: 12.5, color: c.muted)),
          ]),
        ),
        Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
          Text(rupees(r['final_amount']), style: const TextStyle(fontWeight: FontWeight.w700)),
          const SizedBox(height: EafsSpace.xs),
          _status(r),
        ]),
      ]),
    );
  }
}

/// Confirms an external payment. Returns the payment reference ('' allowed) or null when cancelled.
Future<String?> askPayment(BuildContext context, int count) {
  final ref = TextEditingController();
  return showDialog<String>(
    context: context,
    builder: (context) => AlertDialog(
      title: Text(count == 1 ? 'Mark this salary Paid?' : 'Mark $count salaries Paid?'),
      content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
        const Text('Do this only after the money is sent. Paid locks the month and the employee gets their payslip.'),
        const SizedBox(height: EafsSpace.md),
        TextField(controller: ref, maxLength: 100, decoration: const InputDecoration(labelText: 'Payment reference (UTR / UPI, optional)')),
      ]),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Back')),
        FilledButton(onPressed: () => Navigator.pop(context, ref.text.trim()), child: const Text('Mark Paid')),
      ],
    ),
  );
}

/// One employee's salary for the month: day by day, issues, adjustments and actions.
class SalaryReviewPage extends StatefulWidget {
  const SalaryReviewPage({super.key, required this.api, required this.id});
  final EafsApiClient api;
  final String id;

  @override
  State<SalaryReviewPage> createState() => _SalaryReviewPageState();
}

class _SalaryReviewPageState extends State<SalaryReviewPage> {
  int _version = 0;
  bool _busy = false;

  Future<Map<String, dynamic>> _load() async => Map<String, dynamic>.from(await widget.api.get('/api/v1/payroll/${widget.id}') as Map);

  Future<void> _act(Map row, String action, [Map<String, dynamic> extra = const {}]) async {
    setState(() => _busy = true);
    try {
      await widget.api.post('/api/v1/payroll/${widget.id}/$action', {'operation_key': newRequestKey(), 'revision': row['revision'], ...extra});
      if (mounted) {
        showMessage(context, switch (action) { 'approve' => 'Approved', 'paid' => 'Marked Paid · payslip sent', 'reopen' => 'Reopened', 'adjust' => 'Adjustment added', _ => 'Recalculated' });
        setState(() => _version++);
      }
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _adjust(Map row) async {
    final amount = TextEditingController();
    final reason = TextEditingController();
    var kind = 'ADDITION';
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => StatefulBuilder(
        builder: (context, set) => AlertDialog(
          title: const Text('Add adjustment'),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            SegmentedButton<String>(
              segments: const [ButtonSegment(value: 'ADDITION', label: Text('Add (+)')), ButtonSegment(value: 'DEDUCTION', label: Text('Deduct (−)'))],
              selected: {kind},
              onSelectionChanged: (v) => set(() => kind = v.first),
            ),
            TextField(controller: amount, keyboardType: const TextInputType.numberWithOptions(decimal: true), decoration: const InputDecoration(labelText: 'Amount (₹)')),
            TextField(controller: reason, maxLength: 2000, decoration: const InputDecoration(labelText: 'Reason (required)')),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Back')),
            FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Add')),
          ],
        ),
      ),
    );
    final value = num.tryParse(amount.text.trim());
    if (ok != true) return;
    if (value == null || value <= 0 || reason.text.trim().isEmpty) {
      if (mounted) showMessage(context, 'Enter an amount above 0 and a reason.', error: true);
      return;
    }
    await _act(row, 'adjust', {'amount': value.toStringAsFixed(2), 'kind': kind, 'reason': reason.text.trim()});
  }

  Future<void> _rate(Map row) async {
    final amount = TextEditingController();
    final now = DateTime.now();
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Set daily salary rate'),
        content: TextField(
            controller: amount,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: InputDecoration(labelText: 'Daily rate (₹) from ${fmtMonth(DateTime.tryParse('${row['period']}') ?? now)}')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Back')),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Save rate')),
        ],
      ),
    );
    final value = num.tryParse(amount.text.trim());
    if (ok != true || value == null || value < 0) return;
    try {
      await widget.api.post('/api/v1/payroll/rates/${row['employee_id']}',
          {'daily_rate': value.toStringAsFixed(2), 'effective_from': '${row['period']}', 'reason': 'Set from salary review'});
      await _act(row, 'recalculate');
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  Future<void> _payslip() async {
    try {
      final bytes = await widget.api.getBytes('/api/v1/payroll/${widget.id}/payslip.pdf');
      await saveAndOpen(bytes, 'payslip-${widget.id}.pdf');
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return Scaffold(
      appBar: AppBar(title: const Text('Salary review')),
      body: AsyncView<Map<String, dynamic>>(
        key: ValueKey(_version),
        load: _load,
        builder: (context, row, reload) {
          final snap = Map<String, dynamic>.from((row['snapshot'] as Map?) ?? const {});
          final emp = Map<String, dynamic>.from((snap['employee'] as Map?) ?? const {});
          final days = ((snap['days'] as List?) ?? const []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
          final issues = ((snap['issues'] as List?) ?? const []).map((e) => '$e').toList();
          final adjustments = ((row['adjustment_history'] as List?) ?? const []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
          final status = '${row['status']}';
          final needsRate = issues.any((i) => i.contains('Daily salary rate required'));
          return RefreshIndicator(
            onRefresh: reload,
            child: ListView(padding: const EdgeInsets.all(EafsSpace.xl), children: [
              Row(children: [
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('${emp['name'] ?? ''}', style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
                    Text('${emp['employee_code'] ?? ''} · ${emp['branch_name'] ?? ''} · ${fmtMonth(row['period'])}', style: TextStyle(color: c.muted)),
                  ]),
                ),
                GwPill(statusLabel(status), tone: status == 'PAID' ? GwTone.success : status == 'APPROVED' ? GwTone.brand : GwTone.warning),
              ]),
              const SizedBox(height: EafsSpace.md),
              EafsCard(
                child: Wrap(spacing: EafsSpace.xxl, runSpacing: EafsSpace.md, children: [
                  _figure('Earnings', rupees(row['earnings'])),
                  if (snap['reimbursements'] != null) _figure('Reimbursement', rupees(snap['reimbursement_total'])),
                  _figure('Adjustments', rupees(row['adjustments'])),
                  _figure('Payable', rupees(row['final_amount'])),
                  _figure('Paid leave', fmtDays((snap['summary'] as Map?)?['paid_leave_days'] ?? 0)),
                  _figure('LOP', fmtDays((snap['summary'] as Map?)?['lop_days'] ?? 0)),
                ]),
              ),
              if (issues.isNotEmpty) ...[
                const SizedBox(height: EafsSpace.md),
                EafsCard(
                  color: GwTone.danger.bg(context),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('Needs attention', style: TextStyle(fontWeight: FontWeight.w700, color: GwTone.danger.fg(context))),
                    for (final i in issues.take(12)) Text('• $i', style: TextStyle(color: GwTone.danger.fg(context))),
                    if (issues.length > 12) Text('… and ${issues.length - 12} more', style: TextStyle(color: GwTone.danger.fg(context))),
                  ]),
                ),
              ],
              const SizedBox(height: EafsSpace.md),
              Wrap(spacing: EafsSpace.sm, runSpacing: EafsSpace.sm, children: [
                if (status == 'DRAFT') ...[
                  if (needsRate) FilledButton.tonal(onPressed: _busy ? null : () => _rate(row), child: const Text('Set daily rate')),
                  OutlinedButton(onPressed: _busy ? null : () => _act(row, 'recalculate'), child: const Text('Recalculate')),
                  OutlinedButton(onPressed: _busy ? null : () => _adjust(row), child: const Text('Add adjustment')),
                  FilledButton(onPressed: _busy || issues.isNotEmpty ? null : () => _act(row, 'approve'), child: const Text('Approve')),
                ],
                if (status == 'APPROVED') ...[
                  OutlinedButton(onPressed: _busy ? null : () => _act(row, 'reopen'), child: const Text('Reopen')),
                  FilledButton(
                    onPressed: _busy
                        ? null
                        : () async {
                            final ref = await askPayment(context, 1);
                            if (ref != null) await _act(row, 'paid', {'confirm_payment': true, 'payment_reference': ref});
                          },
                    child: const Text('Mark Paid…'),
                  ),
                ],
                if (status == 'PAID') FilledButton.icon(onPressed: _payslip, icon: const Icon(Icons.picture_as_pdf_outlined), label: const Text('Payslip PDF')),
              ]),
              if (adjustments.isNotEmpty) ...[
                const SizedBox(height: EafsSpace.lg),
                const Text('Adjustments', style: TextStyle(fontWeight: FontWeight.w700)),
                for (final a in adjustments)
                  Text('${a['kind'] == 'ADDITION' ? '+' : '−'} ${rupees(a['amount'])} · ${a['reason']} · ${fmtDate(a['created_at'])}', style: TextStyle(color: c.muted)),
              ],
              const SizedBox(height: EafsSpace.lg),
              const Text('Day by day', style: TextStyle(fontWeight: FontWeight.w700)),
              const SizedBox(height: EafsSpace.sm),
              EafsCard(
                padding: EdgeInsets.zero,
                child: Column(children: [
                  for (var i = 0; i < days.length; i++) ...[
                    if (i > 0) Divider(height: 1, color: c.border),
                    _DayRow(days[i]),
                  ],
                ]),
              ),
            ]),
          );
        },
      ),
    );
  }

  Widget _figure(String label, String value) => Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
        Text(label, style: TextStyle(fontSize: 12, color: context.gw.muted)),
        Text(value, style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w800)),
      ]);
}

class _DayRow extends StatelessWidget {
  const _DayRow(this.d);
  final Map<String, dynamic> d;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final issues = ((d['issues'] as List?) ?? const []);
    final state = '${d['state']}';
    final label = switch (state) {
      'PAID_LEAVE' => '${d['leave_kind'] ?? 'Leave'} (paid)',
      'LEAVE' => d['leave_kind'] == 'LOP' ? 'LOP (unpaid)' : 'Leave (unpaid)',
      'FULL_DAY' => 'Full day',
      'HALF_DAY' => 'Half day',
      'COMPLETED' => 'Worked',
      'ABSENT' => d['category'] == 'HOLIDAY' ? 'Holiday' : (d['category'] == 'WEEKLY_OFF' ? 'Weekly off' : 'Absent'),
      _ => statusLabel(state),
    };
    final date = dateOnly(d['date']);
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: EafsSpace.lg, vertical: EafsSpace.sm + 2),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        SizedBox(width: 110, child: Text(date == null ? '—' : fmtDay(date), style: const TextStyle(fontWeight: FontWeight.w600))),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('$label · ${d['payable_hours'] ?? '0'} h${d['late'] == true ? ' · Late' : ''}'),
            for (final i in issues) Text('$i', style: TextStyle(fontSize: 12, color: GwTone.danger.fg(context))),
          ]),
        ),
        Text(rupees(d['earnings']), style: TextStyle(color: d['earnings'] == null ? c.muted : c.text, fontWeight: FontWeight.w600)),
      ]),
    );
  }
}
