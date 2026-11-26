import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

/// Profile (read-only), Paid payslips, own documents, password and sign out.
class MePage extends StatelessWidget {
  const MePage({super.key, required this.session});
  final EafsSession session;

  Future<Map<String, dynamic>> _load() async {
    final api = session.api;
    final payslips = await api.get('/api/v1/payroll/my-payslips') as List;
    List documents = const [];
    try {
      final docs = await api.get('/api/v2/employees/${session.user!.id}/documents') as Map;
      documents = (docs['records'] as List)
          .where((d) => (d as Map)['category'] != 'PAYROLL' && d['category'] != 'SERVICE')
          .toList();
    } catch (_) {
      // Document vault arrives with the v2 backend; older servers simply show none.
    }
    return {'payslips': payslips, 'documents': documents};
  }

  Future<void> _download(BuildContext context, String path, String name) async {
    try {
      await saveAndOpen(await session.api.getBytes(path), name);
    } catch (e) {
      if (context.mounted) showMessage(context, e, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final user = session.user!;
    return AsyncView<Map<String, dynamic>>(
      load: _load,
      builder: (context, data, reload) {
        final payslips = List<Map<String, dynamic>>.from(
            (data['payslips'] as List).map((e) => Map<String, dynamic>.from(e as Map)));
        final documents = List<Map<String, dynamic>>.from(
            (data['documents'] as List).map((e) => Map<String, dynamic>.from(e as Map)));
        return RefreshIndicator(
          onRefresh: reload,
          child: ListView(padding: const EdgeInsets.all(20), children: [
            Container(
              padding: const EdgeInsets.all(18),
              decoration: BoxDecoration(color: EafsColors.primary, borderRadius: BorderRadius.circular(22)),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Container(
                    width: 56,
                    height: 56,
                    alignment: Alignment.center,
                    decoration: BoxDecoration(color: Colors.white24, borderRadius: BorderRadius.circular(18)),
                    child: Text(user.initials,
                        style: const TextStyle(color: Colors.white, fontSize: 20, fontWeight: FontWeight.w700)),
                  ),
                  const SizedBox(width: 14),
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(user.name, style: const TextStyle(color: Colors.white, fontSize: 18, fontWeight: FontWeight.w700)),
                      Text(user.branchName, style: const TextStyle(color: Color(0xFFCCFBF1))),
                    ]),
                  ),
                ]),
                const SizedBox(height: 14),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(color: Colors.black12, borderRadius: BorderRadius.circular(14)),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    const Text('Employee ID', style: TextStyle(color: Color(0xFF99F6E4), fontSize: 11)),
                    Text(user.employeeCode ?? '—',
                        style: const TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.w700, letterSpacing: 0.5)),
                  ]),
                ),
              ]),
            ),
            const SizedBox(height: 20),
            const Text('My payslips', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
            const Text('Shown after salary is marked Paid', style: TextStyle(color: EafsColors.muted, fontSize: 12)),
            const SizedBox(height: 10),
            if (payslips.isEmpty)
              const EafsCard(child: Text('No payslips yet', style: TextStyle(color: EafsColors.muted)))
            else
              for (final p in payslips)
                Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: EafsCard(
                    onTap: () => _download(context, '/api/v1/payroll/${p['id']}/payslip.pdf', 'payslip-${p['period']}.pdf'),
                    child: Row(children: [
                      Expanded(child: Text(fmtMonth(p['period']), style: const TextStyle(fontWeight: FontWeight.w600))),
                      Text('₹ ${p['final_amount'] ?? ''}', style: const TextStyle(fontWeight: FontWeight.w600)),
                      const SizedBox(width: 10),
                      const StatusChip(EafsStatus.paid),
                    ]),
                  ),
                ),
            if (documents.isNotEmpty) ...[
              const SizedBox(height: 20),
              const Text('My documents', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
              const SizedBox(height: 10),
              for (final d in documents)
                Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: EafsCard(
                    onTap: () => _download(context, '${d['download']}', '${d['number'] ?? d['kind']}.pdf'),
                    child: Row(children: [
                      const Icon(Icons.description_outlined, color: EafsColors.primary),
                      const SizedBox(width: 12),
                      Expanded(child: Text('${d['title']}', style: const TextStyle(fontWeight: FontWeight.w600))),
                      const Icon(Icons.download, color: EafsColors.muted),
                    ]),
                  ),
                ),
            ],
            const SizedBox(height: 20),
            EafsCard(
              padding: EdgeInsets.zero,
              child: Column(children: [
                ListTile(
                  leading: const Icon(Icons.lock_outline, color: EafsColors.primary),
                  title: const Text('Change password'),
                  trailing: const Icon(Icons.chevron_right),
                  onTap: () => Navigator.of(context)
                      .push(MaterialPageRoute(builder: (_) => ChangePasswordPage(session: session))),
                ),
                const Divider(height: 1),
                ListTile(
                  leading: const Icon(Icons.logout, color: EafsColors.dangerInk),
                  title: const Text('Sign out'),
                  onTap: session.logout,
                ),
              ]),
            ),
          ]),
        );
      },
    );
  }
}
