import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

import 'announcements_page.dart';

/// Holiday calendar per year. Attendance treats these days as holidays (not absent),
/// and every new holiday is announced to the staff in scope.
class AdminHolidaysPage extends StatefulWidget {
  const AdminHolidaysPage({super.key, required this.session});
  final EafsSession session;

  @override
  State<AdminHolidaysPage> createState() => _AdminHolidaysPageState();
}

class _AdminHolidaysPageState extends State<AdminHolidaysPage> {
  int _year = DateTime.now().month == 12 ? DateTime.now().year + 1 : DateTime.now().year;
  List<Map<String, dynamic>>? _rows;
  Map<String, String> _branchNames = const {};

  EafsApiClient get _api => widget.session.api;

  @override
  void initState() {
    super.initState();
    branchChoices(widget.session).then((b) {
      if (mounted) setState(() => _branchNames = {for (final x in b) '${x['id']}': '${x['name']}'});
    });
    _load();
  }

  Future<void> _load() async {
    setState(() => _rows = null);
    try {
      final rows = await _api.get('/api/v1/shifts/holidays', query: {'start': '$_year-01-01', 'end': '$_year-12-31'}) as List;
      if (mounted) {
        setState(() => _rows = rows.map((e) => Map<String, dynamic>.from(e as Map)).where((h) => h['active'] != false).toList());
      }
    } catch (e) {
      if (mounted) {
        setState(() => _rows = const []);
        showMessage(context, e, error: true);
      }
    }
  }

  Future<void> _importIndia() async {
    List presets;
    try {
      presets = await _api.get('/api/v1/shifts/holidays/presets', query: {'year': '$_year'}) as List;
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
      return;
    }
    if (!mounted) return;
    if (presets.isEmpty) return showMessage(context, 'The official list for $_year is not published yet. Add holidays one by one.');
    String? branch = widget.session.user!.isManager ? null : widget.session.user!.branchId;
    final branches = await branchChoices(widget.session);
    if (!mounted) return;
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => StatefulBuilder(
        builder: (d, set) => AlertDialog(
          title: Text('India holidays $_year'),
          content: SizedBox(
            width: 460,
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('Official Government of India gazetted holidays. Dates already in your calendar are skipped. '
                  'Add state or company holidays after this.', style: TextStyle(color: context.gw.muted, fontSize: 13)),
              const SizedBox(height: 12),
              BranchScopeField(branches: branches, value: branch, allowAll: widget.session.user!.isManager, onChanged: (v) => set(() => branch = v)),
              const SizedBox(height: 12),
              ConstrainedBox(
                constraints: const BoxConstraints(maxHeight: 280),
                child: ListView(shrinkWrap: true, children: [
                  for (final p in presets)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 3),
                      child: Row(children: [
                        SizedBox(width: 110, child: Text(fmtDay(parseDate((p as Map)['holiday_date'])!), style: TextStyle(color: context.gw.muted, fontSize: 13))),
                        Expanded(child: Text('${p['name']}', style: const TextStyle(fontSize: 13.5))),
                      ]),
                    ),
                ]),
              ),
            ]),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(d, true), child: Text('Add ${presets.length} holidays')),
          ],
        ),
      ),
    );
    if (ok != true) return;
    try {
      final r = await _api.post('/api/v1/shifts/holidays/import', {'year': _year, 'branch_id': branch}) as Map;
      if (mounted) showMessage(context, '${r['added']} holidays added${(r['skipped'] ?? 0) > 0 ? ', ${r['skipped']} already there' : ''}. Staff were notified.');
      await _load();
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  Future<void> _add() async {
    final saved = await showDialog<bool>(context: context, builder: (_) => _HolidayDialog(session: widget.session, year: _year));
    if (saved == true) await _load();
  }

  Future<void> _remove(Map<String, dynamic> h) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => AlertDialog(
        title: const Text('Remove holiday?'),
        content: Text('${h['name']} on ${fmtDate(h['holiday_date'])} will become a normal working day.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(d, true), child: const Text('Remove')),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await _api.put('/api/v1/shifts/holidays/${h['id']}', {
        'name': h['name'],
        'holiday_date': h['holiday_date'],
        'branch_id': h['branch_id'],
        'active': false,
        'expected_revision': h['revision'],
        'reason': 'Removed from the holiday calendar',
      });
      if (mounted) showMessage(context, 'Holiday removed.');
      await _load();
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final user = widget.session.user!;
    final rows = _rows;
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(padding: const EdgeInsets.all(EafsSpace.xxl), children: [
        GwPageHeader(
          title: 'Holidays',
          subtitle: 'Holidays are not counted as absent. Staff are notified of every new holiday.',
          actions: [
            OutlinedButton.icon(onPressed: _importIndia, icon: const Icon(Icons.flag_outlined), label: const Text('Add India holidays')),
            FilledButton.icon(onPressed: _add, icon: const Icon(Icons.add), label: const Text('Add holiday')),
          ],
        ),
        const SizedBox(height: EafsSpace.xl),
        Row(children: [
          IconButton(onPressed: () { _year--; _load(); }, icon: const Icon(Icons.chevron_left)),
          Text('$_year', style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
          IconButton(onPressed: () { _year++; _load(); }, icon: const Icon(Icons.chevron_right)),
          const Spacer(),
          if (rows != null) Text('${rows.length} holidays', style: TextStyle(color: context.gw.muted)),
        ]),
        const SizedBox(height: 8),
        if (rows == null)
          const Padding(padding: EdgeInsets.all(40), child: Center(child: CircularProgressIndicator()))
        else if (rows.isEmpty)
          EmptyState(icon: Icons.beach_access_outlined, title: 'No holidays for $_year', message: 'Use "Add India holidays" to load the official list in one click.')
        else
          EafsCard(
            padding: EdgeInsets.zero,
            child: Column(children: [
              for (var i = 0; i < rows.length; i++) ...[
                if (i > 0) const Divider(height: 1),
                HolidayTile(
                  item: {...rows[i], 'branch_name': _branchNames['${rows[i]['branch_id']}']},
                  trailing: (user.isManager || rows[i]['branch_id'] == user.branchId)
                      ? IconButton(tooltip: 'Remove', onPressed: () => _remove(rows[i]), icon: const Icon(Icons.delete_outline))
                      : null,
                ),
              ],
            ]),
          ),
      ]),
    );
  }
}

class _HolidayDialog extends StatefulWidget {
  const _HolidayDialog({required this.session, required this.year});
  final EafsSession session;
  final int year;

  @override
  State<_HolidayDialog> createState() => _HolidayDialogState();
}

class _HolidayDialogState extends State<_HolidayDialog> {
  final _name = TextEditingController();
  DateTime? _date;
  String? _branch;
  bool _saving = false;
  List<Map<String, dynamic>> _branches = const [];

  @override
  void initState() {
    super.initState();
    if (!widget.session.user!.isManager) _branch = widget.session.user!.branchId;
    branchChoices(widget.session).then((b) {
      if (mounted) setState(() => _branches = b);
    });
  }

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (_name.text.trim().isEmpty || _date == null) return showMessage(context, 'Enter the holiday name and date.', error: true);
    setState(() => _saving = true);
    try {
      await widget.session.api.post('/api/v1/shifts/holidays', {
        'name': _name.text.trim(),
        'holiday_date': '${_date!.year}-${two(_date!.month)}-${two(_date!.day)}',
        'branch_id': _branch,
        'reason': 'Holiday calendar',
      });
      if (mounted) {
        Navigator.pop(context, true);
        showMessage(context, 'Holiday added and announced to staff.');
      }
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: const Text('Add holiday'),
        content: SizedBox(
          width: 420,
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            TextField(controller: _name, maxLength: 150, decoration: const InputDecoration(labelText: 'Holiday name', hintText: 'e.g. Onam, Pongal, Company day')),
            const SizedBox(height: 8),
            ListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Date'),
              subtitle: Text(_date == null ? 'Not chosen' : fmtDay(_date!)),
              trailing: TextButton(
                onPressed: () async {
                  final d = await showDatePicker(
                    context: context,
                    initialDate: DateTime(widget.year, DateTime.now().year == widget.year ? DateTime.now().month : 1, 1),
                    firstDate: DateTime(widget.year - 1),
                    lastDate: DateTime(widget.year + 1, 12, 31),
                  );
                  if (d != null) setState(() => _date = d);
                },
                child: const Text('Choose'),
              ),
            ),
            const SizedBox(height: 8),
            BranchScopeField(branches: _branches, value: _branch, allowAll: widget.session.user!.isManager, onChanged: (v) => setState(() => _branch = v)),
          ]),
        ),
        actions: [
          TextButton(onPressed: _saving ? null : () => Navigator.pop(context, false), child: const Text('Cancel')),
          FilledButton(onPressed: _saving ? null : _save, child: Text(_saving ? 'Saving…' : 'Add')),
        ],
      );
}
