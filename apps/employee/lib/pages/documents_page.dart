import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

/// My documents (design brief §9.10–9.11): employment letters, payslips and service report PDFs,
/// grouped by category. Only documents the server allows for this employee are listed.
class DocumentsPage extends StatelessWidget {
  const DocumentsPage({super.key, required this.session});
  final EafsSession session;

  static const _groups = {
    'EXIT': ('Relieving & experience letters', Icons.workspace_premium_outlined, GwTone.brand),
    'EMPLOYMENT': ('Employment documents', Icons.badge_outlined, GwTone.brand),
    'PAYROLL': ('Salary documents', Icons.receipt_long_outlined, GwTone.success),
    'SERVICE': ('Service reports', Icons.description_outlined, GwTone.info),
    'JOINING': ('Joining documents', Icons.folder_outlined, GwTone.neutral),
  };

  Future<List<Map<String, dynamic>>> _load() async {
    final data = await session.api.get('/api/v2/employees/${session.user!.id}/documents') as Map;
    return List<Map<String, dynamic>>.from((data['records'] as List).map((e) => Map<String, dynamic>.from(e as Map)));
  }

  Future<void> _download(BuildContext context, Map<String, dynamic> d) async {
    try {
      final mime = '${d['mime'] ?? 'application/pdf'}';
      final ext = mime == 'image/jpeg' ? 'jpg' : 'pdf';
      final name = d['number'] != null ? '${d['number']}.$ext' : '${d['kind']}-${d['id']}.$ext';
      await saveAndOpen(await session.api.getBytes('${d['download']}'), name, mime: mime);
    } catch (e) {
      if (context.mounted) showMessage(context, e, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return AsyncView<List<Map<String, dynamic>>>(
      load: _load,
      builder: (context, docs, reload) {
        final byGroup = <String, List<Map<String, dynamic>>>{};
        for (final d in docs) {
          byGroup.putIfAbsent('${d['category']}', () => []).add(d);
        }
        return RefreshIndicator(
          onRefresh: reload,
          child: ListView(padding: const EdgeInsets.fromLTRB(16, 20, 16, 24), children: [
            const Text('Documents', style: TextStyle(fontSize: 24, fontWeight: FontWeight.w700, letterSpacing: -0.3)),
            const SizedBox(height: 4),
            Text('Official PDFs issued by Grazetech', style: TextStyle(color: c.muted)),
            const SizedBox(height: 16),
            if (docs.isEmpty)
              const EmptyState(
                  icon: Icons.folder_open_outlined,
                  title: 'No documents yet',
                  message: 'Payslips, service reports and letters appear here once they are issued.')
            else
              for (final entry in _groups.entries)
                if (byGroup[entry.key] != null) ...[
                  Padding(
                    padding: const EdgeInsets.fromLTRB(4, 8, 4, 8),
                    child: Text(entry.value.$1.toUpperCase(),
                        style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, letterSpacing: 1, color: c.muted)),
                  ),
                  EafsCard(
                    padding: EdgeInsets.zero,
                    child: Column(children: [
                      for (var i = 0; i < byGroup[entry.key]!.length; i++) ...[
                        if (i > 0) const Divider(height: 1),
                        ListTile(
                          minTileHeight: 58,
                          leading: GwIconTile(entry.value.$2, tone: entry.value.$3),
                          title: Text('${byGroup[entry.key]![i]['title']}', style: const TextStyle(fontWeight: FontWeight.w600)),
                          subtitle: Text([
                            if (byGroup[entry.key]![i]['number'] != null) '${byGroup[entry.key]![i]['number']}',
                            fmtDate(byGroup[entry.key]![i]['date']),
                          ].join(' · ')),
                          trailing: Icon(Icons.download_outlined, color: c.accent),
                          onTap: () => _download(context, byGroup[entry.key]![i]),
                        ),
                      ],
                    ]),
                  ),
                  const SizedBox(height: 8),
                ],
          ]),
        );
      },
    );
  }
}
