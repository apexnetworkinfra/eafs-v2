import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

/// All service reports in scope: one-page PDF and the customer-signed copies uploaded by the engineer.
class ServiceReportsPage extends StatefulWidget {
  const ServiceReportsPage({super.key, required this.session});
  final EafsSession session;

  @override
  State<ServiceReportsPage> createState() => _ServiceReportsPageState();
}

class _ServiceReportsPageState extends State<ServiceReportsPage> {
  final _q = TextEditingController();
  String? _status;
  List<Map<String, dynamic>>? _rows;
  int _total = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _q.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() => _rows = null);
    try {
      final d = await widget.session.api.get('/api/v1/service-reports', query: {
        'limit': '100',
        if (_q.text.trim().isNotEmpty) 'q': _q.text.trim(),
        if (_status != null) 'status': _status!,
      }) as Map;
      if (mounted) {
        setState(() {
          _rows = (d['records'] as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();
          _total = ((d['summary'] as Map?)?['total'] as num?)?.toInt() ?? _rows!.length;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() => _rows = const []);
        showMessage(context, e, error: true);
      }
    }
  }

  Future<void> _pdf(Map<String, dynamic> r) async {
    try {
      final bytes = await widget.session.api.getBytes('/api/v1/service-reports/${r['id']}/pdf');
      await saveAndOpen(bytes, '${r['reference']}.pdf');
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  Future<void> _signed(Map<String, dynamic> r) async {
    try {
      final rows = await widget.session.api.get('/api/v1/service-reports/${r['id']}/signed-copies') as List;
      final copies = rows.map((e) => Map<String, dynamic>.from(e as Map)).toList();
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (d) => AlertDialog(
          title: Text('Signed copies · ${r['reference']}'),
          content: SizedBox(
            width: 480,
            child: copies.isEmpty
                ? const Text('The engineer has not uploaded the customer-signed copy yet.')
                : Column(mainAxisSize: MainAxisSize.min, children: [
                    for (final c in copies)
                      ListTile(
                        contentPadding: EdgeInsets.zero,
                        leading: Icon(c['mime'] == 'application/pdf' ? Icons.picture_as_pdf_outlined : Icons.image_outlined),
                        title: Text('${c['file_name']}', style: const TextStyle(fontSize: 13.5)),
                        subtitle: Text(fmtDate(c['uploaded_at'])),
                        trailing: const Icon(Icons.download_outlined),
                        onTap: () async {
                          final bytes = await widget.session.api.getBytes('/api/v1/service-reports/${r['id']}/signed-copies/${c['id']}');
                          await saveAndOpen(bytes, '${c['file_name']}', mime: '${c['mime']}');
                        },
                      ),
                  ]),
          ),
          actions: [TextButton(onPressed: () => Navigator.pop(d), child: const Text('Close'))],
        ),
      );
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final rows = _rows;
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(padding: const EdgeInsets.all(EafsSpace.xxl), children: [
        const GwPageHeader(title: 'Service Reports', subtitle: 'One-page reports from engineers, with the customer-signed copy.'),
        const SizedBox(height: EafsSpace.xl),
        Wrap(spacing: 10, runSpacing: 10, crossAxisAlignment: WrapCrossAlignment.center, children: [
          SizedBox(
            width: 320,
            child: TextField(
              controller: _q,
              onSubmitted: (_) => _load(),
              decoration: InputDecoration(prefixIcon: const Icon(Icons.search), hintText: 'Customer, engineer, ID or report no.',
                  suffixIcon: IconButton(icon: const Icon(Icons.arrow_forward), onPressed: _load)),
            ),
          ),
          for (final s in const [(null, 'All'), ('RESOLVED', 'Completed'), ('NOT_RESOLVED', 'Pending')])
            ChoiceChip(label: Text(s.$2), selected: _status == s.$1, onSelected: (_) {
              _status = s.$1;
              _load();
            }),
        ]),
        const SizedBox(height: 16),
        if (rows == null)
          const Padding(padding: EdgeInsets.all(40), child: Center(child: CircularProgressIndicator()))
        else if (rows.isEmpty)
          const EmptyState(icon: Icons.description_outlined, title: 'No service reports found')
        else ...[
          Text('$_total reports', style: TextStyle(color: c.muted)),
          const SizedBox(height: 8),
          EafsCard(
            padding: EdgeInsets.zero,
            child: Column(children: [
              for (var i = 0; i < rows.length; i++) ...[
                if (i > 0) const Divider(height: 1),
                _Row(row: rows[i], onPdf: () => _pdf(rows[i]), onSigned: () => _signed(rows[i])),
              ],
            ]),
          ),
        ],
      ]),
    );
  }
}

class _Row extends StatelessWidget {
  const _Row({required this.row, required this.onPdf, required this.onSigned});
  final Map<String, dynamic> row;
  final VoidCallback onPdf;
  final VoidCallback onSigned;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final d = row['details'] is Map ? row['details'] as Map : const {};
    final signed = (row['signed_copies'] ?? 0) > 0;
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
      child: Row(children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('${d['customer_name'] ?? row['issue']}', maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w600)),
            const SizedBox(height: 2),
            Text('${row['reference']} · ${fmtDate(row['service_date'])} · ${row['employee_name']} (${row['employee_code'] ?? '—'}) · ${row['branch_name']}',
                maxLines: 2, overflow: TextOverflow.ellipsis, style: TextStyle(color: c.muted, fontSize: 12.5)),
          ]),
        ),
        const SizedBox(width: 8),
        GwPill(row['resolution_status'] == 'RESOLVED' ? 'Completed' : 'Pending', tone: row['resolution_status'] == 'RESOLVED' ? GwTone.success : GwTone.warning),
        const SizedBox(width: 4),
        IconButton(tooltip: 'Report PDF', onPressed: onPdf, icon: const Icon(Icons.picture_as_pdf_outlined)),
        IconButton(
          tooltip: signed ? 'Signed copy' : 'Signed copy not uploaded',
          onPressed: onSigned,
          icon: Icon(signed ? Icons.verified_outlined : Icons.draw_outlined, color: signed ? GwTone.success.fg(context) : c.muted),
        ),
      ]),
    );
  }
}
