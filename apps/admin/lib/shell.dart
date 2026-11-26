import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

import 'pages/branches_page.dart';
import 'pages/coming_soon_page.dart';
import 'pages/dashboard_page.dart';
import 'pages/employees_page.dart';
import 'pages/hr_accounts_page.dart';
import 'pages/joining_page.dart';

class AdminModule {
  const AdminModule(this.label, this.icon, {this.managerOnly = false});
  final String label;
  final IconData icon;
  final bool managerOnly;
}

/// Modules from the v2 spec. HR/Admin never sees Branches, HR/Admin accounts, Salary or Transfers.
const adminModules = <AdminModule>[
  AdminModule('Dashboard', Icons.dashboard_outlined),
  AdminModule('Employees', Icons.groups_outlined),
  AdminModule('Branches', Icons.apartment_outlined, managerOnly: true),
  AdminModule('HR/Admin accounts', Icons.admin_panel_settings_outlined, managerOnly: true),
  AdminModule('New joining', Icons.person_add_alt),
  AdminModule('Attendance', Icons.fact_check_outlined),
  AdminModule('Shifts', Icons.schedule_outlined),
  AdminModule('Corrections & leave', Icons.edit_calendar_outlined),
  AdminModule('Service reports', Icons.description_outlined),
  AdminModule('Salary', Icons.payments_outlined, managerOnly: true),
  AdminModule('Branch transfers', Icons.swap_horiz, managerOnly: true),
  AdminModule('Announcements', Icons.campaign_outlined),
  AdminModule('Reports & downloads', Icons.download_outlined),
  AdminModule('Settings', Icons.settings_outlined),
];

/// Side menu on wide screens (web, Windows); drawer on phones (Android admin app).
class AdminShell extends StatefulWidget {
  const AdminShell({super.key, required this.session});
  final EafsSession session;

  @override
  State<AdminShell> createState() => _AdminShellState();
}

class _AdminShellState extends State<AdminShell> {
  int _selected = 0;

  List<AdminModule> get _modules =>
      adminModules.where((m) => !m.managerOnly || widget.session.user!.isManager).toList();

  Widget _page(AdminModule module) {
    final s = widget.session;
    return switch (module.label) {
      'Dashboard' => DashboardPage(session: s),
      'Employees' => EmployeesPage(session: s),
      'Branches' => BranchesPage(session: s),
      'HR/Admin accounts' => HrAccountsPage(session: s),
      'New joining' => JoiningPage(session: s),
      _ => ComingSoonPage(module: module.label, icon: module.icon),
    };
  }

  Widget _menu({required bool inDrawer}) {
    final user = widget.session.user!;
    final modules = _modules;
    return Container(
      width: 264,
      color: EafsColors.ink,
      child: SafeArea(
        child: Column(children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 20, 20, 16),
            child: Row(children: [
              Container(
                width: 38,
                height: 38,
                alignment: Alignment.center,
                decoration: BoxDecoration(color: EafsColors.primary, borderRadius: BorderRadius.circular(10)),
                child: const Text('GW', style: TextStyle(color: Colors.white, fontWeight: FontWeight.w700)),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  const Text('Grazetech Workforce',
                      style: TextStyle(color: Colors.white, fontWeight: FontWeight.w700, fontSize: 14)),
                  Text(user.roleLabel, style: const TextStyle(color: Color(0xFF94A3B8), fontSize: 11),
                      overflow: TextOverflow.ellipsis),
                ]),
              ),
            ]),
          ),
          Expanded(
            child: ListView.builder(
              padding: const EdgeInsets.symmetric(horizontal: 12),
              itemCount: modules.length,
              itemBuilder: (context, i) {
                final selected = i == _selected;
                final colour = selected ? Colors.white : const Color(0xFFCBD5E1);
                return Padding(
                  padding: const EdgeInsets.only(bottom: 2),
                  child: ListTile(
                    dense: true,
                    minTileHeight: 42,
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                    selected: selected,
                    selectedTileColor: const Color(0x2E14B8A6),
                    leading: Icon(modules[i].icon, size: 20, color: colour),
                    title: Text(modules[i].label,
                        style: TextStyle(color: colour, fontSize: 13, fontWeight: selected ? FontWeight.w600 : FontWeight.w500)),
                    onTap: () {
                      setState(() => _selected = i);
                      if (inDrawer) Navigator.of(context).pop();
                    },
                  ),
                );
              },
            ),
          ),
          const Divider(color: Color(0xFF1E293B), height: 1),
          ListTile(
            leading: CircleAvatar(
              radius: 16,
              backgroundColor: EafsColors.primary,
              child: Text(user.initials, style: const TextStyle(color: Colors.white, fontSize: 12)),
            ),
            title: Text(user.name, style: const TextStyle(color: Colors.white, fontSize: 13), overflow: TextOverflow.ellipsis),
            trailing: IconButton(
              tooltip: 'Sign out',
              icon: const Icon(Icons.logout, color: Color(0xFFCBD5E1), size: 20),
              onPressed: widget.session.logout,
            ),
          ),
        ]),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final modules = _modules;
    if (_selected >= modules.length) _selected = 0;
    final module = modules[_selected];
    final wide = MediaQuery.sizeOf(context).width >= 960;
    final page = KeyedSubtree(key: ValueKey(module.label), child: _page(module));
    if (wide) {
      return Scaffold(body: Row(children: [_menu(inDrawer: false), Expanded(child: page)]));
    }
    return Scaffold(
      appBar: AppBar(title: Text(module.label)),
      drawer: Drawer(child: _menu(inDrawer: true)),
      body: page,
    );
  }
}
