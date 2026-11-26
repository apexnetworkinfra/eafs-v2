import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

import '../widgets/account_dialogs.dart';

/// Manager only: one HR/Admin account per branch; create, activate/deactivate, reset password.
class HrAccountsPage extends StatefulWidget {
  const HrAccountsPage({super.key, required this.session});
  final EafsSession session;

  @override
  State<HrAccountsPage> createState() => _HrAccountsPageState();
}

class _HrAccountsPageState extends State<HrAccountsPage> {
  int _version = 0;

  Future<Map<String, dynamic>> _load() async {
    final api = widget.session.api;
    final results = await Future.wait([
      api.get('/api/v1/employees', query: {'limit': '100'}),
      api.get('/api/v1/branches', query: {'active_only': 'true'}),
    ]);
    final accounts = (results[0] as List)
        .map((e) => Map<String, dynamic>.from(e as Map))
        .where((e) => e['role'] == 'LOCATION_ADMIN')
        .toList();
    final branches = (results[1] as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    return {'accounts': accounts, 'branches': branches};
  }

  Future<void> _create(List<Map<String, dynamic>> branches) async {
    final created = await showDialog<bool>(
        context: context, builder: (_) => CreateAccountDialog(session: widget.session, role: 'LOCATION_ADMIN', branches: branches));
    if (created == true) setState(() => _version++);
  }

  Future<void> _toggle(Map<String, dynamic> a) async {
    final active = a['active'] == true;
    final ok = await confirm(context,
        title: active ? 'Deactivate ${a['name']}?' : 'Activate ${a['name']}?',
        message: active ? 'They will be signed out and cannot sign in until activated again.' : 'They will be able to sign in again.',
        action: active ? 'Deactivate' : 'Activate');
    if (!ok) return;
    try {
      await widget.session.api.put('/api/v1/employees/${a['id']}', accountBody(a, active: !active));
      setState(() => _version++);
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    return AsyncView<Map<String, dynamic>>(
      key: ValueKey(_version),
      load: _load,
      builder: (context, data, reload) {
        final accounts = List<Map<String, dynamic>>.from(data['accounts'] as List);
        final branches = List<Map<String, dynamic>>.from(data['branches'] as List);
        return RefreshIndicator(
          onRefresh: reload,
          child: ListView(padding: const EdgeInsets.all(EafsSpace.xxl), children: [
            Row(children: [
              const Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('HR/Admin accounts', style: TextStyle(fontSize: 24, fontWeight: FontWeight.w700, letterSpacing: -0.3)),
                  SizedBox(height: 4),
                  Text('One HR/Admin per branch. They manage only their own branch.', style: TextStyle(color: EafsColors.muted)),
                ]),
              ),
              FilledButton.icon(
                style: FilledButton.styleFrom(minimumSize: const Size(0, 44)),
                onPressed: () => _create(branches),
                icon: const Icon(Icons.person_add_alt),
                label: const Text('New HR/Admin'),
              ),
            ]),
            const SizedBox(height: EafsSpace.xl),
            if (accounts.isEmpty) const EmptyState(icon: Icons.admin_panel_settings_outlined, title: 'No HR/Admin accounts yet'),
            for (final a in accounts)
              Padding(
                padding: const EdgeInsets.only(bottom: 10),
                child: EafsCard(
                  child: Wrap(
                    spacing: 12,
                    runSpacing: 10,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    alignment: WrapAlignment.spaceBetween,
                    children: [
                      Row(mainAxisSize: MainAxisSize.min, children: [
                        CircleAvatar(
                          backgroundColor: EafsColors.primaryTint,
                          child: Text('${a['name']}'.isEmpty ? '?' : '${a['name']}'[0].toUpperCase(),
                              style: const TextStyle(color: EafsColors.primary, fontWeight: FontWeight.w700)),
                        ),
                        const SizedBox(width: 12),
                        Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Row(mainAxisSize: MainAxisSize.min, children: [
                            Text('${a['name']}', style: const TextStyle(fontWeight: FontWeight.w600)),
                            const SizedBox(width: 8),
                            if (a['active'] != true) const StatusChip(EafsStatus.relieved, label: 'Inactive'),
                          ]),
                          Text('${a['email']} · ${a['branch_name'] ?? 'No branch'}',
                              style: const TextStyle(color: EafsColors.muted, fontSize: 12)),
                        ]),
                      ]),
                      Row(mainAxisSize: MainAxisSize.min, children: [
                        OutlinedButton(
                          onPressed: () => showDialog(
                              context: context, builder: (_) => ResetPasswordDialog(session: widget.session, account: a)),
                          child: const Text('Reset password'),
                        ),
                        const SizedBox(width: 8),
                        TextButton(
                          onPressed: () => _toggle(a),
                          child: Text(a['active'] == true ? 'Deactivate' : 'Activate',
                              style: TextStyle(color: a['active'] == true ? EafsColors.dangerInk : EafsColors.primary)),
                        ),
                      ]),
                    ],
                  ),
                ),
              ),
          ]),
        );
      },
    );
  }
}
