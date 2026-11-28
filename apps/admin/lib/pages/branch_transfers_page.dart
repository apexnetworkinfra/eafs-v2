import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

/// Branch Transfers (Manager only; switched on in Settings). History is kept: past days stay with
/// the old branch, and from the effective date attendance, leave and HR/Admin access follow the new one.
class BranchTransfersPage extends StatefulWidget {
  const BranchTransfersPage({super.key, required this.session, this.openSettings});
  final EafsSession session;
  final VoidCallback? openSettings;

  @override
  State<BranchTransfersPage> createState() => _BranchTransfersPageState();
}

class _BranchTransfersPageState extends State<BranchTransfersPage> {
  int _version = 0;
  EafsApiClient get _api => widget.session.api;

  Future<Map<String, dynamic>> _load() async => Map<String, dynamic>.from(await _api.get('/api/v1/branch-transfers') as Map);

  Future<void> _new() async {
    final done = await showDialog<bool>(context: context, builder: (_) => _TransferDialog(api: _api));
    if (done == true && mounted) {
      showMessage(context, 'Transfer saved');
      setState(() => _version++);
    }
  }

  Future<void> _cancel(Map r) async {
    try {
      await _api.post('/api/v1/branch-transfers/${r['id']}/cancel', {});
      if (mounted) {
        showMessage(context, 'Transfer cancelled');
        setState(() => _version++);
      }
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return AsyncView<Map<String, dynamic>>(
      key: ValueKey(_version),
      load: _load,
      builder: (context, data, reload) {
        final on = data['enabled'] == true;
        final rows = ((data['records'] as List?) ?? const []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
        return RefreshIndicator(
          onRefresh: reload,
          child: ListView(padding: const EdgeInsets.all(EafsSpace.xxl), children: [
            GwPageHeader(
              title: 'Branch Transfers',
              subtitle: 'Move an employee to another branch from a date. Past days stay with the old branch.',
              actions: [
                FilledButton.icon(
                  style: FilledButton.styleFrom(minimumSize: const Size(0, kEafsMinTouch)),
                  onPressed: on ? _new : null,
                  icon: const Icon(Icons.swap_horiz),
                  label: const Text('New transfer'),
                ),
              ],
            ),
            const SizedBox(height: EafsSpace.lg),
            if (!on)
              EafsCard(
                color: GwTone.warning.bg(context),
                child: Row(children: [
                  Icon(Icons.info_outline, color: GwTone.warning.fg(context)),
                  const SizedBox(width: EafsSpace.md),
                  Expanded(child: Text('Branch transfers are off. Turn them on in Settings → Attendance.', style: TextStyle(color: GwTone.warning.fg(context)))),
                  if (widget.openSettings != null) TextButton(onPressed: widget.openSettings, child: const Text('Open Settings')),
                ]),
              ),
            const SizedBox(height: EafsSpace.md),
            if (rows.isEmpty)
              const EmptyState(icon: Icons.swap_horiz, title: 'No transfers yet', message: 'Transfers and their history appear here.')
            else
              for (final r in rows)
                Padding(
                  padding: const EdgeInsets.only(bottom: EafsSpace.sm + 2),
                  child: EafsCard(
                    child: Row(children: [
                      const GwIconTile(Icons.swap_horiz, size: 40),
                      const SizedBox(width: EafsSpace.md),
                      Expanded(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text('${r['employee_name']} · ${r['employee_code'] ?? ''}', style: const TextStyle(fontWeight: FontWeight.w700)),
                          Text('${r['from_branch_name']} → ${r['to_branch_name']} · from ${fmtDate(r['effective_from'])}', style: const TextStyle(fontWeight: FontWeight.w500)),
                          Text('${r['reason']} · by ${r['created_by_name']}, ${fmtDate(r['created_at'])}', style: TextStyle(fontSize: 12, color: c.muted)),
                        ]),
                      ),
                      Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
                        GwPill(switch ('${r['status']}') { 'DONE' => 'Done', 'SCHEDULED' => 'Scheduled', _ => 'Cancelled' },
                            tone: switch ('${r['status']}') { 'DONE' => GwTone.success, 'SCHEDULED' => GwTone.warning, _ => GwTone.neutral }),
                        if (r['status'] == 'SCHEDULED') TextButton(onPressed: () => _cancel(r), child: const Text('Cancel')),
                      ]),
                    ]),
                  ),
                ),
          ]),
        );
      },
    );
  }
}

class _TransferDialog extends StatefulWidget {
  const _TransferDialog({required this.api});
  final EafsApiClient api;

  @override
  State<_TransferDialog> createState() => _TransferDialogState();
}

class _TransferDialogState extends State<_TransferDialog> {
  final _reason = TextEditingController();
  List<Map<String, dynamic>> _people = const [];
  List<Map<String, dynamic>> _branches = const [];
  Map<String, dynamic>? _person;
  String? _to;
  DateTime _from = DateTime.now();
  String? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    Future.wait([
      widget.api.get('/api/v1/employees', query: {'limit': '100', 'active_only': 'true'}),
      widget.api.get('/api/v1/branches'),
    ]).then((r) {
      if (!mounted) return;
      setState(() {
        _people = (r[0] as List).map((e) => Map<String, dynamic>.from(e as Map)).where((e) => e['role'] == 'EMPLOYEE').toList();
        _branches = (r[1] as List).map((e) => Map<String, dynamic>.from(e as Map)).where((b) => b['active'] != false).toList();
      });
    }, onError: (Object e) {
      if (mounted) setState(() => _error = '$e');
    });
  }

  Future<void> _save() async {
    if (_person == null || _to == null || _reason.text.trim().isEmpty) {
      setState(() => _error = 'Choose the employee, the new branch and add a reason.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.api.post('/api/v1/branch-transfers',
          {'employee_id': _person!['id'], 'to_branch_id': _to, 'effective_from': isoDate(_from), 'reason': _reason.text.trim()});
      if (mounted) Navigator.pop(context, true);
    } on EafsApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final now = DateTime.now();
    return AlertDialog(
      title: const Text('New branch transfer'),
      content: SizedBox(
        width: 420,
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Autocomplete<Map<String, dynamic>>(
            displayStringForOption: (p) => '${p['name']} · ${p['employee_code'] ?? ''} · ${p['branch_name'] ?? ''}',
            optionsBuilder: (v) => _people.where((p) => '${p['name']} ${p['employee_code'] ?? ''}'.toLowerCase().contains(v.text.toLowerCase())),
            onSelected: (p) => setState(() => _person = p),
            fieldViewBuilder: (context, controller, focus, submit) => TextField(
                controller: controller, focusNode: focus, decoration: const InputDecoration(labelText: 'Employee', prefixIcon: Icon(Icons.search))),
          ),
          const SizedBox(height: EafsSpace.md),
          DropdownButtonFormField<String>(
            initialValue: _to,
            isExpanded: true,
            decoration: const InputDecoration(labelText: 'Move to branch'),
            items: [
              for (final b in _branches.where((b) => '${b['id']}' != '${_person?['branch_id']}'))
                DropdownMenuItem(value: '${b['id']}', child: Text('${b['name']}', overflow: TextOverflow.ellipsis)),
            ],
            onChanged: (v) => setState(() => _to = v),
          ),
          const SizedBox(height: EafsSpace.md),
          OutlinedButton.icon(
            style: OutlinedButton.styleFrom(minimumSize: const Size.fromHeight(kEafsMinTouch)),
            onPressed: () async {
              final d = await showDatePicker(context: context, firstDate: DateTime(now.year, now.month, now.day), lastDate: now.add(const Duration(days: 366)), initialDate: _from);
              if (d != null) setState(() => _from = d);
            },
            icon: const Icon(Icons.event_outlined),
            label: Text('From ${fmtDay(_from)}'),
          ),
          const SizedBox(height: EafsSpace.md),
          TextField(controller: _reason, maxLength: 1000, decoration: const InputDecoration(labelText: 'Reason (required)')),
          if (_error != null) Text(_error!, style: TextStyle(color: GwTone.danger.fg(context))),
        ]),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
        FilledButton(onPressed: _busy ? null : _save, child: Text(_busy ? 'Saving…' : 'Save transfer')),
      ],
    );
  }
}
