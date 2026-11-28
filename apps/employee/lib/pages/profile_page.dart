import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

/// Profile (read-only), Paid payslips, appearance, password and sign out (design brief §9.9, §9.12).
class ProfilePage extends StatelessWidget {
  const ProfilePage({super.key, required this.session, required this.appearance});
  final EafsSession session;
  final EafsAppearance appearance;

  Future<List<Map<String, dynamic>>> _load() async {
    final rows = await session.api.get('/api/v1/payroll/my-payslips') as List;
    return rows.map((e) => Map<String, dynamic>.from(e as Map)).toList();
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
    final c = context.gw;
    final heading = TextStyle(fontSize: 12, fontWeight: FontWeight.w600, letterSpacing: 1, color: c.muted);
    return AsyncView<List<Map<String, dynamic>>>(
      load: _load,
      builder: (context, payslips, reload) => RefreshIndicator(
        onRefresh: reload,
        child: ListView(padding: const EdgeInsets.fromLTRB(16, 20, 16, 24), children: [
          const Text('Profile', style: TextStyle(fontSize: 24, fontWeight: FontWeight.w700, letterSpacing: -0.3)),
          const SizedBox(height: 16),
          Container(
            clipBehavior: Clip.antiAlias,
            decoration: BoxDecoration(color: EafsColors.navy, borderRadius: BorderRadius.circular(EafsRadius.card)),
            child: Stack(children: [
              const Positioned(right: -4, top: -2, child: GwStars(width: 120, height: 70, opacity: .32)),
              Padding(
                padding: const EdgeInsets.all(16),
                child: Row(children: [
                  CircleAvatar(
                    radius: 28,
                    backgroundColor: EafsColors.primary,
                    child: Text(user.initials,
                        style: const TextStyle(color: Colors.white, fontSize: 18, fontWeight: FontWeight.w700)),
                  ),
                  const SizedBox(width: 14),
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(user.name, style: const TextStyle(color: Colors.white, fontSize: 18, fontWeight: FontWeight.w700)),
                      const SizedBox(height: 2),
                      Text('${user.employeeCode ?? '—'} · ${user.branchName}',
                          style: const TextStyle(color: Color(0xFFA7B3C4), fontSize: 13)),
                    ]),
                  ),
                ]),
              ),
            ]),
          ),
          const SizedBox(height: 12),
          EafsCard(
            child: Column(children: [
              InfoRow('Employee ID', user.employeeCode ?? ''),
              InfoRow('Branch', user.branchName),
              InfoRow('Email', user.email),
            ]),
          ),
          const SizedBox(height: 12),
          EafsCard(
            padding: EdgeInsets.zero,
            child: Column(children: [
              ListTile(
                minTileHeight: 52,
                leading: const GwIconTile(Icons.campaign_outlined),
                title: const Text('Announcements'),
                trailing: Icon(Icons.chevron_right, color: c.muted),
                onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => AnnouncementsPage(api: session.api))),
              ),
              const Divider(height: 1),
              ListTile(
                minTileHeight: 52,
                leading: const GwIconTile(Icons.beach_access_outlined, tone: GwTone.success),
                title: const Text('Holiday calendar'),
                trailing: Icon(Icons.chevron_right, color: c.muted),
                onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => HolidaysPage(api: session.api))),
              ),
            ]),
          ),
          const SizedBox(height: 24),
          Text('PAYSLIPS', style: heading),
          const SizedBox(height: 8),
          if (payslips.isEmpty)
            EafsCard(child: Text('No payslips yet. They appear here after salary is marked Paid.', style: TextStyle(color: c.muted)))
          else
            EafsCard(
              padding: EdgeInsets.zero,
              child: Column(children: [
                for (var i = 0; i < payslips.length; i++) ...[
                  if (i > 0) const Divider(height: 1),
                  ListTile(
                    minTileHeight: 56,
                    leading: const GwIconTile(Icons.receipt_long_outlined, tone: GwTone.success),
                    title: Text(fmtMonth(payslips[i]['period']), style: const TextStyle(fontWeight: FontWeight.w600)),
                    subtitle: Text('₹ ${payslips[i]['final_amount'] ?? ''}'),
                    trailing: Icon(Icons.download_outlined, color: c.accent),
                    onTap: () => _download(context, '/api/v1/payroll/${payslips[i]['id']}/payslip.pdf',
                        'payslip-${payslips[i]['period']}.pdf'),
                  ),
                ],
              ]),
            ),
          const SizedBox(height: 24),
          Text('APPEARANCE', style: heading),
          const SizedBox(height: 8),
          SizedBox(width: double.infinity, child: AppearancePicker(appearance: appearance)),
          const SizedBox(height: 24),
          Text('ACCOUNT', style: heading),
          const SizedBox(height: 8),
          EafsCard(
            padding: EdgeInsets.zero,
            child: Column(children: [
              ListTile(
                minTileHeight: 52,
                leading: Icon(Icons.lock_outline, color: c.accent),
                title: const Text('Change password'),
                trailing: Icon(Icons.chevron_right, color: c.muted),
                onTap: () => Navigator.of(context)
                    .push(MaterialPageRoute(builder: (_) => ChangePasswordPage(session: session))),
              ),
              const Divider(height: 1),
              ListTile(
                minTileHeight: 52,
                leading: Icon(Icons.logout, color: GwTone.danger.fg(context)),
                title: const Text('Sign out'),
                onTap: session.logout,
              ),
            ]),
          ),
          const SizedBox(height: 16),
          const Center(child: BuildLabel()),
        ]),
      ),
    );
  }
}
