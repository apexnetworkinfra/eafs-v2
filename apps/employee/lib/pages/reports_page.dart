import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';
import 'package:uuid/uuid.dart';

/// Own service reports and the new-report form. Each report opens as its PDF.
class ReportsPage extends StatefulWidget {
  const ReportsPage({super.key, required this.session});
  final EafsSession session;

  @override
  State<ReportsPage> createState() => _ReportsPageState();
}

class _ReportsPageState extends State<ReportsPage> {
  int _version = 0;

  Future<List<Map<String, dynamic>>> _load() async {
    final data = await widget.session.api.get('/api/v1/service-reports', query: {'limit': '50'}) as Map;
    return List<Map<String, dynamic>>.from((data['records'] as List).map((e) => Map<String, dynamic>.from(e as Map)));
  }

  Future<void> _open(Map<String, dynamic> r) async {
    try {
      final bytes = await widget.session.api.getBytes('/api/v1/service-reports/${r['id']}/pdf');
      await saveAndOpen(bytes, '${r['reference']}.pdf');
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
        backgroundColor: EafsColors.primary,
        foregroundColor: Colors.white,
        icon: const Icon(Icons.add),
        label: const Text('New report'),
        onPressed: () async {
          final saved = await Navigator.of(context)
              .push<bool>(MaterialPageRoute(builder: (_) => NewReportPage(session: widget.session)));
          if (saved == true) setState(() => _version++);
        },
      ),
      body: AsyncView<List<Map<String, dynamic>>>(
        key: ValueKey(_version),
        load: _load,
        builder: (context, rows, reload) => RefreshIndicator(
          onRefresh: reload,
          child: ListView(padding: const EdgeInsets.fromLTRB(20, 20, 20, 96), children: [
            const Text('Service reports', style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700)),
            const SizedBox(height: 14),
            if (rows.isEmpty)
              const EmptyState(icon: Icons.description_outlined, title: 'No reports yet',
                  message: 'Tap "New report" after a service visit.')
            else
              for (final r in rows)
                Padding(
                  padding: const EdgeInsets.only(bottom: 10),
                  child: EafsCard(
                    onTap: () => _open(r),
                    child: Row(children: [
                      Expanded(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text('${r['reference']} · ${fmtDate(r['service_date'])}',
                              style: const TextStyle(fontWeight: FontWeight.w600)),
                          const SizedBox(height: 2),
                          Text('${r['issue']}', maxLines: 2, overflow: TextOverflow.ellipsis,
                              style: TextStyle(color: context.gw.muted, fontSize: 13)),
                        ]),
                      ),
                      const SizedBox(width: 10),
                      StatusChip(r['resolution_status'] == 'RESOLVED' ? EafsStatus.resolved : EafsStatus.notResolved),
                    ]),
                  ),
                ),
          ]),
        ),
      ),
    );
  }
}

class NewReportPage extends StatefulWidget {
  const NewReportPage({super.key, required this.session});
  final EafsSession session;

  @override
  State<NewReportPage> createState() => _NewReportPageState();
}

class _NewReportPageState extends State<NewReportPage> {
  final _issue = TextEditingController();
  final _resolution = TextEditingController();
  final _next = TextEditingController();
  String? _status;
  bool _busy = false;
  // One key per form so a retried submit never creates a duplicate report.
  final String _key = const Uuid().v4();

  @override
  void dispose() {
    _issue.dispose();
    _resolution.dispose();
    _next.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_issue.text.trim().isEmpty || _resolution.text.trim().isEmpty || _status == null) {
      showMessage(context, 'Fill in the issue, the resolution and choose a status', error: true);
      return;
    }
    setState(() => _busy = true);
    try {
      await widget.session.api.post('/api/v1/service-reports', {
        'issue': _issue.text.trim(),
        'resolution': _resolution.text.trim(),
        'next_visit': _next.text.trim(),
        'resolution_status': _status,
      }, _key);
      if (!mounted) return;
      showMessage(context, 'Report submitted. The PDF is ready in your reports.');
      Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _label(String text) => Padding(
        padding: const EdgeInsets.only(bottom: 6, top: 16),
        child: Text(text, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
      );

  Widget _statusButton(String value, String label, Color ink, Color soft, IconData icon) {
    final selected = _status == value;
    return Expanded(
      child: OutlinedButton.icon(
        style: OutlinedButton.styleFrom(
          minimumSize: const Size(0, 52),
          foregroundColor: ink,
          backgroundColor: selected ? soft : context.gw.surface,
          side: BorderSide(color: selected ? ink : context.gw.border, width: selected ? 2 : 1),
        ),
        onPressed: () => setState(() => _status = value),
        icon: Icon(icon, size: 18),
        label: Text(label),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final user = widget.session.user!;
    return Scaffold(
      appBar: AppBar(title: const Text('New service report')),
      body: SafeArea(
        child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
          Container(
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(color: context.gw.accentSoft, borderRadius: BorderRadius.circular(EafsRadius.card)),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('SERVICE ENGINEER',
                  style: TextStyle(color: context.gw.accent, fontSize: 11, fontWeight: FontWeight.w700, letterSpacing: 0.6)),
              const SizedBox(height: 4),
              Text(user.name, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
              Text('${user.employeeCode ?? ''} · ${user.branchName}', style: TextStyle(color: context.gw.muted)),
            ]),
          ),
          _label('Issue description'),
          TextField(controller: _issue, maxLines: 3, maxLength: 4000,
              decoration: const InputDecoration(hintText: 'What was the problem?')),
          _label('Resolution provided'),
          TextField(controller: _resolution, maxLines: 3, maxLength: 8000,
              decoration: const InputDecoration(hintText: 'What did you do to fix it?')),
          _label('Next visit / service schedule (optional)'),
          TextField(controller: _next, maxLength: 2000, decoration: const InputDecoration(hintText: 'e.g. Mon 30 Nov, 11:00')),
          _label('Status'),
          Row(children: [
            _statusButton('RESOLVED', 'Resolved', GwTone.success.fg(context), GwTone.success.bg(context), Icons.check),
            const SizedBox(width: 10),
            _statusButton('NOT_RESOLVED', 'Not resolved', GwTone.danger.fg(context), GwTone.danger.bg(context), Icons.close),
          ]),
          const SizedBox(height: 24),
          FilledButton(onPressed: _busy ? null : _submit, child: Text(_busy ? 'Submitting…' : 'Submit report')),
        ]),
      ),
    );
  }
}
