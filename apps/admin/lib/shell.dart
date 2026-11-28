import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

import 'pages/announcements_page.dart';
import 'pages/branch_transfers_page.dart';
import 'pages/branches_page.dart';
import 'pages/holidays_page.dart';
import 'pages/coming_soon_page.dart';
import 'pages/corrections_leave_page.dart';
import 'pages/dashboard_page.dart';
import 'pages/employees_page.dart';
import 'pages/expense_claims_page.dart';
import 'pages/hr_accounts_page.dart';
import 'pages/joining_page.dart';
import 'pages/live_attendance_page.dart';
import 'pages/phone_home_page.dart';
import 'pages/reports_page.dart';
import 'pages/salary_page.dart';
import 'pages/service_reports_page.dart';
import 'pages/settings_page.dart';

class AdminModule {
  const AdminModule(this.label, this.icon, this.group, {this.managerOnly = false});
  final String label;
  final IconData icon;
  final String group;
  final bool managerOnly;
}

/// Modules and sidebar groups from the design brief (§14).
/// HR/Admin never sees Branches, Branch Transfers, Salary or HR/Admin Accounts.
const adminModules = <AdminModule>[
  AdminModule('Dashboard', Icons.grid_view_outlined, 'Workspace'),
  AdminModule('Live Attendance', Icons.monitor_heart_outlined, 'Workspace'),
  AdminModule('Employees', Icons.groups_outlined, 'People'),
  AdminModule('New Joining', Icons.person_add_alt_outlined, 'People'),
  AdminModule('Shifts', Icons.schedule_outlined, 'People'),
  AdminModule('Corrections & Leave', Icons.event_available_outlined, 'People'),
  AdminModule('Expense Claims', Icons.receipt_long_outlined, 'People'),
  AdminModule('Holidays', Icons.beach_access_outlined, 'People'),
  AdminModule('Service Reports', Icons.description_outlined, 'Operations'),
  AdminModule('Branches', Icons.apartment_outlined, 'Operations', managerOnly: true),
  AdminModule('Branch Transfers', Icons.swap_horiz, 'Operations', managerOnly: true),
  AdminModule('Salary', Icons.currency_rupee, 'Administration', managerOnly: true),
  AdminModule('HR/Admin Accounts', Icons.admin_panel_settings_outlined, 'Administration', managerOnly: true),
  AdminModule('Announcements', Icons.campaign_outlined, 'Administration'),
  AdminModule('Reports & Downloads', Icons.bar_chart_outlined, 'Insights'),
  AdminModule('Settings', Icons.tune_outlined, 'Configuration'),
];

/// The four modules on the phone's bottom bar (the fifth tab is "More").
const mobileTabs = <String, String>{
  'Dashboard': 'Home',
  'Live Attendance': 'Live',
  'Employees': 'Employees',
  'Corrections & Leave': 'Approvals',
};

/// Desktop: navy grouped sidebar + top header. Tablet: icon-only sidebar.
/// Phone: header + bottom navigation (Home, Attendance, Employees, Reports, More). Never a sidebar on phones.
class AdminShell extends StatefulWidget {
  const AdminShell({super.key, required this.session});
  final EafsSession session;

  @override
  State<AdminShell> createState() => _AdminShellState();
}

class _AdminShellState extends State<AdminShell> {
  String _current = 'Dashboard';
  int _pending = 0; // leave + corrections waiting: badge on the Approvals tab

  @override
  void initState() {
    super.initState();
    GwPush.start(widget.session, app: 'ADMIN');
    leaveChanged.addListener(_refreshPending);
    expensesChanged.addListener(_refreshPending);
    _refreshPending();
  }

  @override
  void dispose() {
    leaveChanged.removeListener(_refreshPending);
    expensesChanged.removeListener(_refreshPending);
    super.dispose();
  }

  Future<void> _refreshPending() async {
    final api = widget.session.api;
    var total = 0;
    try {
      total += ((await api.get('/api/v1/leave/requests', query: {'status': 'PENDING', 'limit': '1'}) as Map)['pending_count'] as num).toInt();
    } catch (_) {}
    try {
      total += ((await api.get('/api/v1/expenses', query: {'status': 'PENDING', 'limit': '1'}) as Map)['pending_count'] as num).toInt();
    } catch (_) {}
    try {
      total += ((await api.get('/api/v1/corrections', query: {'status': 'PENDING', 'limit': '100'}) as Map)['records'] as List).length;
    } catch (_) {}
    if (mounted && total != _pending) setState(() => _pending = total);
  }

  EafsUser get _user => widget.session.user!;
  List<AdminModule> get _modules => adminModules.where((m) => !m.managerOnly || _user.isManager).toList();
  AdminModule get _module => _modules.firstWhere((m) => m.label == _current, orElse: () => _modules.first);

  void _open(String label) {
    setState(() => _current = label);
    _refreshPending();
  }

  Widget _page(AdminModule module) {
    final s = widget.session;
    return switch (module.label) {
      'Dashboard' => DashboardPage(session: s, open: _open),
      'Live Attendance' => LiveAttendancePage(session: s),
      'Employees' => EmployeesPage(session: s),
      'Branches' => BranchesPage(session: s),
      'HR/Admin Accounts' => HrAccountsPage(session: s),
      'New Joining' => JoiningPage(session: s),
      'Announcements' => AdminAnnouncementsPage(session: s),
      'Holidays' => AdminHolidaysPage(session: s),
      'Settings' => SettingsPage(session: s),
      'Service Reports' => ServiceReportsPage(session: s),
      'Corrections & Leave' => CorrectionsLeavePage(session: s, onChanged: _refreshPending),
      'Salary' => SalaryPage(session: s),
      'Expense Claims' => ExpenseClaimsPage(session: s, onChanged: _refreshPending),
      'Reports & Downloads' => ReportsPage(session: s),
      'Branch Transfers' => BranchTransfersPage(session: s, openSettings: () => _open('Settings')),
      _ => ComingSoonPage(module: module.label, icon: module.icon),
    };
  }

  Future<void> _changePassword() => Navigator.of(context)
      .push(MaterialPageRoute(builder: (_) => ChangePasswordPage(session: widget.session)));

  Widget _userMenu({required bool onDark, bool showName = false}) {
    final user = _user;
    return PopupMenuButton<String>(
      tooltip: 'Account',
      position: PopupMenuPosition.under,
      onSelected: (v) => v == 'password' ? _changePassword() : widget.session.logout(),
      itemBuilder: (_) => [
        PopupMenuItem(
          enabled: false,
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(user.name, style: TextStyle(fontWeight: FontWeight.w600, color: context.gw.text)),
            Text(user.roleLabel, style: TextStyle(fontSize: 12, color: context.gw.muted)),
          ]),
        ),
        const PopupMenuDivider(),
        const PopupMenuItem(value: 'password', child: ListTile(leading: Icon(Icons.lock_outline), title: Text('Change password'))),
        const PopupMenuItem(value: 'logout', child: ListTile(leading: Icon(Icons.logout), title: Text('Sign out'))),
      ],
      child: Padding(
        padding: const EdgeInsets.all(4),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          CircleAvatar(
            radius: 18,
            backgroundColor: EafsColors.primary,
            child: Text(user.initials, style: const TextStyle(color: Colors.white, fontSize: 12, fontWeight: FontWeight.w600)),
          ),
          if (showName) ...[
            const SizedBox(width: 10),
            Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
              Text(user.name.split(' ').first,
                  style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: onDark ? Colors.white : context.gw.text)),
              Text(user.isManager ? 'Manager' : 'HR/Admin',
                  style: TextStyle(fontSize: 11.5, color: onDark ? const Color(0xFF93A1B5) : context.gw.muted)),
            ]),
          ],
        ]),
      ),
    );
  }

  // ---------------------------------------------------------------- desktop / tablet

  Widget _sidebar({required bool compact}) {
    final modules = _modules;
    final groups = <String, List<AdminModule>>{};
    for (final m in modules) {
      groups.putIfAbsent(m.group, () => []).add(m);
    }
    return Container(
      width: compact ? 76 : 256,
      color: EafsColors.navy,
      child: SafeArea(
        child: Column(children: [
          Padding(
            padding: EdgeInsets.fromLTRB(compact ? 14 : 18, 18, 14, 14),
            child: Row(children: [
              const GwLogo(size: 44),
              if (!compact) ...[const SizedBox(width: 12), const GwWordmark(onDark: true)],
            ]),
          ),
          if (!compact)
            Container(
              margin: const EdgeInsets.fromLTRB(14, 0, 14, 8),
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
              decoration: BoxDecoration(
                border: Border.all(color: const Color(0xFF243247)),
                borderRadius: BorderRadius.circular(10),
              ),
              child: Row(children: [
                Container(width: 8, height: 8, decoration: const BoxDecoration(color: Color(0xFF3FBF8A), shape: BoxShape.circle)),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(_user.isManager ? 'All branches' : _user.branchName,
                        style: const TextStyle(color: Colors.white, fontSize: 12.5, fontWeight: FontWeight.w600),
                        overflow: TextOverflow.ellipsis),
                    Text(_user.isManager ? 'Manager access' : 'HR/Admin access',
                        style: const TextStyle(color: Color(0xFF93A1B5), fontSize: 11.5)),
                  ]),
                ),
              ]),
            ),
          Expanded(
            child: ListView(padding: const EdgeInsets.symmetric(horizontal: 12), children: [
              for (final entry in groups.entries) ...[
                if (compact)
                  const Padding(padding: EdgeInsets.symmetric(vertical: 8), child: Divider(color: Color(0xFF1E2A3D)))
                else
                  Padding(
                    padding: const EdgeInsets.fromLTRB(10, 14, 10, 6),
                    child: Text(entry.key.toUpperCase(),
                        style: const TextStyle(color: Color(0xFF7F8DA3), fontSize: 11, fontWeight: FontWeight.w600, letterSpacing: 1.1)),
                  ),
                for (final m in entry.value) _NavItem(module: m, compact: compact, selected: m.label == _module.label, onTap: () => _open(m.label)),
              ],
            ]),
          ),
          const Divider(color: Color(0xFF1E2A3D), height: 1),
          Padding(
            padding: const EdgeInsets.all(12),
            child: Align(alignment: compact ? Alignment.center : Alignment.centerLeft, child: _userMenu(onDark: true, showName: !compact)),
          ),
        ]),
      ),
    );
  }

  Widget _header(AdminModule module) {
    final c = context.gw;
    return Container(
      height: 64,
      padding: const EdgeInsets.symmetric(horizontal: 24),
      decoration: BoxDecoration(color: c.surface, border: Border(bottom: BorderSide(color: c.border))),
      child: Row(children: [
        Text(module.group, style: TextStyle(color: c.muted, fontSize: 13)),
        Padding(padding: const EdgeInsets.symmetric(horizontal: 8), child: Text('/', style: TextStyle(color: c.muted))),
        Text(module.label, style: TextStyle(color: c.text, fontSize: 13, fontWeight: FontWeight.w600)),
        const Spacer(),
        Container(
          height: 38,
          padding: const EdgeInsets.symmetric(horizontal: 12),
          decoration: BoxDecoration(border: Border.all(color: c.border), borderRadius: BorderRadius.circular(8)),
          child: Row(children: [
            Icon(Icons.apartment_outlined, size: 17, color: c.muted),
            const SizedBox(width: 8),
            Text(_user.isManager ? 'All branches' : _user.branchName, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500)),
          ]),
        ),
        const SizedBox(width: 12),
        _userMenu(onDark: false),
      ]),
    );
  }

  // ---------------------------------------------------------------- phone

  int get _tabIndex {
    final keys = mobileTabs.keys.toList();
    final i = keys.indexOf(_module.label);
    return i < 0 ? 4 : i;
  }

  Widget _phone(AdminModule module, Widget page) {
    final keys = mobileTabs.keys.toList();
    return Scaffold(
      appBar: module.label == 'Dashboard'
          ? null
          : AppBar(
              titleSpacing: 16,
              title: Row(children: [
                const GwLogo(size: 34, tile: false),
                const SizedBox(width: 10),
                Expanded(child: Text(module.label, overflow: TextOverflow.ellipsis)),
              ]),
              actions: [NotificationBell(api: widget.session.api), const SizedBox(width: 6), _userMenu(onDark: false), const SizedBox(width: 8)],
            ),
      body: module.label == 'Dashboard' ? SafeArea(child: PhoneHomePage(session: widget.session, open: _open)) : page,
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tabIndex,
        onDestinationSelected: (i) => i == 4 ? _open('__more__') : _open(keys[i]),
        destinations: [
          const NavigationDestination(icon: Icon(Icons.home_outlined), selectedIcon: Icon(Icons.home_rounded), label: 'Home'),
          const NavigationDestination(icon: Icon(Icons.monitor_heart_outlined), selectedIcon: Icon(Icons.monitor_heart), label: 'Live'),
          const NavigationDestination(icon: Icon(Icons.groups_outlined), selectedIcon: Icon(Icons.groups), label: 'Employees'),
          NavigationDestination(
            icon: Badge(isLabelVisible: _pending > 0, label: Text('$_pending'), child: const Icon(Icons.fact_check_outlined)),
            selectedIcon: Badge(isLabelVisible: _pending > 0, label: Text('$_pending'), child: const Icon(Icons.fact_check)),
            label: 'Approvals',
          ),
          const NavigationDestination(icon: Icon(Icons.menu_rounded), label: 'More'),
        ],
      ),
    );
  }

  Widget _morePage() {
    final c = context.gw;
    final groups = <String, List<AdminModule>>{};
    for (final m in _modules.where((m) => !mobileTabs.containsKey(m.label))) {
      groups.putIfAbsent(m.group, () => []).add(m);
    }
    return ListView(padding: const EdgeInsets.all(16), children: [
      for (final entry in groups.entries) ...[
        Padding(
          padding: const EdgeInsets.fromLTRB(4, 8, 4, 8),
          child: Text(entry.key.toUpperCase(),
              style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600, letterSpacing: 1.1, color: c.muted)),
        ),
        EafsCard(
          padding: EdgeInsets.zero,
          child: Column(children: [
            for (var i = 0; i < entry.value.length; i++) ...[
              if (i > 0) Divider(height: 1, color: c.border),
              ListTile(
                minTileHeight: 48,
                leading: Icon(entry.value[i].icon, color: c.accent),
                title: Text(entry.value[i].label, style: const TextStyle(fontWeight: FontWeight.w500)),
                trailing: Icon(Icons.chevron_right, color: c.muted),
                onTap: () => _open(entry.value[i].label),
              ),
            ],
          ]),
        ),
      ],
      const SizedBox(height: 16),
      OutlinedButton.icon(onPressed: widget.session.logout, icon: const Icon(Icons.logout), label: const Text('Sign out')),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    final width = MediaQuery.sizeOf(context).width;
    if (width < 760) {
      if (_current == '__more__') {
        return _phone(const AdminModule('More', Icons.menu, ''), _morePage());
      }
      final module = _module;
      return _phone(module, KeyedSubtree(key: ValueKey(module.label), child: _page(module)));
    }
    if (_current == '__more__') _current = 'Dashboard';
    final module = _module;
    return Scaffold(
      body: Row(children: [
        _sidebar(compact: width < 1100),
        Expanded(
          child: Column(children: [
            _header(module),
            Expanded(child: KeyedSubtree(key: ValueKey(module.label), child: _page(module))),
          ]),
        ),
      ]),
    );
  }
}

class _NavItem extends StatelessWidget {
  const _NavItem({required this.module, required this.compact, required this.selected, required this.onTap});
  final AdminModule module;
  final bool compact;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final colour = selected ? Colors.white : const Color(0xFFC9D3E1);
    final item = Material(
      color: selected ? EafsColors.primary : Colors.transparent,
      borderRadius: BorderRadius.circular(8),
      child: InkWell(
        borderRadius: BorderRadius.circular(8),
        onTap: onTap,
        child: SizedBox(
          height: 40,
          child: Row(mainAxisAlignment: compact ? MainAxisAlignment.center : MainAxisAlignment.start, children: [
            if (!compact) const SizedBox(width: 10),
            Icon(module.icon, size: 20, color: selected ? Colors.white : const Color(0xFF93A1B5)),
            if (!compact) ...[
              const SizedBox(width: 12),
              Expanded(
                child: Text(module.label,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(color: colour, fontSize: 13.5, fontWeight: selected ? FontWeight.w600 : FontWeight.w500)),
              ),
            ],
          ]),
        ),
      ),
    );
    return Padding(
      padding: const EdgeInsets.only(bottom: 2),
      child: compact ? Tooltip(message: module.label, child: item) : item,
    );
  }
}
