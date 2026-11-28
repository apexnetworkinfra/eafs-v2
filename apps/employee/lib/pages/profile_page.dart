import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

import 'expenses_page.dart';

/// Profile (read-only), Paid payslips, appearance, password and sign out (design brief §9.9, §9.12).
class ProfilePage extends StatelessWidget {
  const ProfilePage({super.key, required this.session, required this.appearance, required this.openDocuments});
  final VoidCallback openDocuments;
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
          const Text('Profile', style: TextStyle(fontSize: 24, fontWeight: FontWeight.w800, letterSpacing: -0.4)),
          const SizedBox(height: 14),
          Container(
            clipBehavior: Clip.antiAlias,
            decoration: BoxDecoration(color: EafsColors.hero, borderRadius: BorderRadius.circular(22)),
            child: Stack(children: [
              const Positioned(right: -4, top: -2, child: GwStars(width: 120, height: 70, opacity: .28)),
              Padding(
                padding: const EdgeInsets.all(16),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Row(children: [
                    Container(
                      width: 62,
                      height: 62,
                      decoration: BoxDecoration(color: const Color(0xFFDCE7FB), borderRadius: BorderRadius.circular(20)),
                      alignment: Alignment.center,
                      child: Text(user.initials, style: const TextStyle(color: EafsColors.primary, fontSize: 22, fontWeight: FontWeight.w800)),
                    ),
                    const SizedBox(width: 14),
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text(user.name, style: const TextStyle(color: Colors.white, fontSize: 18, fontWeight: FontWeight.w800)),
                        const SizedBox(height: 2),
                        Text(user.branchName, style: const TextStyle(color: Color(0xFFA7B3C4), fontSize: 13)),
                        const SizedBox(height: 6),
                        Wrap(spacing: 6, children: [
                          _Tag(user.employeeCode ?? '—', const Color(0x2493C5FD), const Color(0xFFBFDBFE)),
                          const _Tag('Active', Color(0x2434D399), Color(0xFFA7F3D0)),
                        ]),
                      ]),
                    ),
                  ]),
                  const SizedBox(height: 14),
                  SizedBox(
                    width: double.infinity,
                    child: OutlinedButton.icon(
                      style: OutlinedButton.styleFrom(foregroundColor: Colors.white, side: const BorderSide(color: Colors.white24), minimumSize: const Size(0, 44)),
                      onPressed: () => showDialog<void>(context: context, builder: (_) => _IdCard(user: user)),
                      icon: const Icon(Icons.badge_outlined, size: 18),
                      label: const Text('Show digital ID card'),
                    ),
                  ),
                ]),
              ),
            ]),
          ),
          const SizedBox(height: 12),
          FaceConsentCard(api: session.api, takePhoto: takeReferencePhoto),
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
                leading: const GwIconTile(Icons.folder_outlined, tone: GwTone.info),
                title: const Text('My documents'),
                trailing: Icon(Icons.chevron_right, color: c.muted),
                onTap: openDocuments,
              ),
              const Divider(height: 1),
              ListTile(
                minTileHeight: 52,
                leading: const GwIconTile(Icons.receipt_long_outlined, tone: GwTone.success),
                title: const Text('Expense claims'),
                trailing: Icon(Icons.chevron_right, color: c.muted),
                onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => ExpensesPage(session: session))),
              ),
              const Divider(height: 1),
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

class _Tag extends StatelessWidget {
  const _Tag(this.text, this.bg, this.fg);
  final String text;
  final Color bg;
  final Color fg;

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
        decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(8)),
        child: Text(text, style: TextStyle(color: fg, fontSize: 11, fontWeight: FontWeight.w700)),
      );
}

/// Digital ID card to show at a client site or the office gate.
class _IdCard extends StatelessWidget {
  const _IdCard({required this.user});
  final EafsUser user;

  @override
  Widget build(BuildContext context) => Dialog(
        clipBehavior: Clip.antiAlias,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(24)),
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Container(
            width: double.infinity,
            color: EafsColors.hero,
            padding: const EdgeInsets.fromLTRB(20, 20, 20, 18),
            child: const Row(children: [
              GwLogo(size: 40),
              SizedBox(width: 12),
              Text('EMPLOYEE ID CARD', style: TextStyle(color: Colors.white, fontWeight: FontWeight.w800, letterSpacing: 1.2, fontSize: 13)),
            ]),
          ),
          Padding(
            padding: const EdgeInsets.all(22),
            child: Column(children: [
              CircleAvatar(
                radius: 42,
                backgroundColor: const Color(0xFFDCE7FB),
                child: Text(user.initials, style: const TextStyle(color: EafsColors.primary, fontSize: 28, fontWeight: FontWeight.w800)),
              ),
              const SizedBox(height: 14),
              Text(user.name, textAlign: TextAlign.center, style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
              const SizedBox(height: 4),
              Text(user.employeeCode ?? '—', style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: EafsColors.primary, letterSpacing: 1)),
              const SizedBox(height: 12),
              InfoRow('Branch', user.branchName),
              InfoRow('Email', user.email),
              const SizedBox(height: 8),
              Text('Grazetech Workforce', style: TextStyle(fontSize: 11.5, color: context.gw.muted)),
            ]),
          ),
        ]),
      );
}
