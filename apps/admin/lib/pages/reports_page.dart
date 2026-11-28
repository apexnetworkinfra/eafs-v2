import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

/// Reports & Downloads: monthly Excel registers and the service-report ZIP.
/// HR/Admin always gets their own branch; the Manager picks all or one branch.
class ReportsPage extends StatefulWidget {
  const ReportsPage({super.key, required this.session});
  final EafsSession session;

  @override
  State<ReportsPage> createState() => _ReportsPageState();
}

const _registers = [
  ('attendance', 'Attendance register', 'Employee × day grid: P / H / A / CL / SL / EL / LOP / HO / OFF, with totals.', Icons.grid_on_outlined, GwTone.brand),
  ('leave', 'Leave register', 'Leave requests in the month and each person’s CL / SL / EL / LOP balance.', Icons.event_note_outlined, GwTone.info),
  ('late-absent', 'Late & absent', 'Every late or absent day with shift start, punch-in and minutes late.', Icons.running_with_errors_outlined, GwTone.warning),
  ('branch-summary', 'Branch summary', 'Per branch: staff, present, late, absent, leave, LOP and attendance %.', Icons.apartment_outlined, GwTone.success),
];

class _ReportsPageState extends State<ReportsPage> {
  late DateTime _month = DateTime(DateTime.now().year, DateTime.now().month);
  String _branch = '';
  String? _busy;
  List<Map<String, dynamic>> _branches = const [];

  EafsUser get _user => widget.session.user!;
  String get _key => '${_month.year}-${two(_month.month)}';

  @override
  void initState() {
    super.initState();
    if (_user.isManager) {
      widget.session.api.get('/api/v1/branches').then((v) {
        if (mounted) setState(() => _branches = (v as List).map((e) => Map<String, dynamic>.from(e as Map)).toList());
      }, onError: (_) {});
    }
  }

  Future<void> _download(String id, Future<void> Function() action) async {
    setState(() => _busy = id);
    try {
      await action();
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = null);
    }
  }

  Future<void> _register(String kind) => _download(kind, () async {
        final bytes = await widget.session.api.getBytes('/api/v1/registers/$kind.xlsx', query: {'month': _key, 'branch_id': _branch});
        await saveAndOpen(bytes, '$kind-$_key.xlsx', mime: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
      });

  Future<void> _zip() => _download('zip', () async {
        final last = DateTime(_month.year, _month.month + 1, 0);
        final bytes = await widget.session.api.getBytes('/api/v1/service-reports/export.zip',
            query: {'start': isoDate(_month), 'end': isoDate(last), 'branch_id': _branch});
        await saveAndOpen(bytes, 'service-reports-$_key.zip', mime: 'application/zip');
      });

  Widget _card(String id, String title, String text, IconData icon, GwTone tone, VoidCallback onTap, String button) {
    final c = context.gw;
    return EafsCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          GwIconTile(icon, tone: tone, size: 40),
          const SizedBox(width: EafsSpace.md),
          Expanded(child: Text(title, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700))),
        ]),
        const SizedBox(height: EafsSpace.sm),
        Text(text, style: TextStyle(fontSize: 13, color: c.muted)),
        const SizedBox(height: EafsSpace.md),
        Align(
          alignment: Alignment.centerRight,
          child: FilledButton.tonalIcon(
            style: FilledButton.styleFrom(minimumSize: const Size(0, kEafsMinTouch)),
            onPressed: _busy != null ? null : onTap,
            icon: Icon(_busy == id ? Icons.hourglass_top : Icons.download_outlined, size: 18),
            label: Text(_busy == id ? 'Preparing…' : button),
          ),
        ),
      ]),
    );
  }

  @override
  Widget build(BuildContext context) {
    final now = DateTime.now();
    final current = _month.year == now.year && _month.month == now.month;
    return ListView(padding: const EdgeInsets.all(EafsSpace.xxl), children: [
      const GwPageHeader(title: 'Reports & Downloads', subtitle: 'Monthly registers as Excel files.'),
      const SizedBox(height: EafsSpace.lg),
      Wrap(spacing: EafsSpace.md, runSpacing: EafsSpace.md, crossAxisAlignment: WrapCrossAlignment.center, children: [
        Row(mainAxisSize: MainAxisSize.min, children: [
          IconButton(tooltip: 'Previous month', onPressed: () => setState(() => _month = DateTime(_month.year, _month.month - 1)), icon: const Icon(Icons.chevron_left)),
          Text(fmtMonth(_month), style: const TextStyle(fontWeight: FontWeight.w700)),
          IconButton(
              tooltip: 'Next month',
              onPressed: current ? null : () => setState(() => _month = DateTime(_month.year, _month.month + 1)),
              icon: const Icon(Icons.chevron_right)),
        ]),
        if (_user.isManager)
          SizedBox(
            width: 220,
            child: DropdownButtonFormField<String>(
              key: ValueKey('b$_branch${_branches.length}'),
              initialValue: _branch,
              isExpanded: true,
              decoration: const InputDecoration(labelText: 'Branch', isDense: true),
              items: [
                const DropdownMenuItem(value: '', child: Text('All branches')),
                for (final b in _branches) DropdownMenuItem(value: '${b['id']}', child: Text('${b['name']}', overflow: TextOverflow.ellipsis)),
              ],
              onChanged: (v) => setState(() => _branch = v ?? ''),
            ),
          )
        else
          GwPill(_user.branchName.isEmpty ? 'Your branch' : _user.branchName, tone: GwTone.neutral),
      ]),
      const SizedBox(height: EafsSpace.lg),
      LayoutBuilder(builder: (context, box) {
        final columns = box.maxWidth >= 720 ? 2 : 1;
        final width = (box.maxWidth - (columns - 1) * EafsSpace.md) / columns;
        return Wrap(spacing: EafsSpace.md, runSpacing: EafsSpace.md, children: [
          for (final r in _registers) SizedBox(width: width, child: _card(r.$1, r.$2, r.$3, r.$4, r.$5, () => _register(r.$1), 'Download Excel')),
          SizedBox(
            width: width,
            child: _card('zip', 'Service reports ZIP', 'All service-report PDFs for the month, one folder per employee (up to 25 employees).',
                Icons.folder_zip_outlined, GwTone.neutral, _zip, 'Download ZIP'),
          ),
        ]);
      }),
    ]);
  }
}
