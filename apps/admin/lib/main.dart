import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

void main() => runApp(const AdminApp());

class AdminApp extends StatelessWidget {
  const AdminApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'EA&FS Admin',
      debugShowCheckedModeBanner: false,
      theme: EafsTheme.light(),
      home: const AdminShell(),
    );
  }
}

/// Admin modules from the v2 spec (the public QR verify page is not a menu
/// item). The menu will be filtered by role
/// (Manager sees all; HR/Admin never sees branches, HR accounts, salary
/// or transfers) once login is wired in Phase 3.
const adminModules = <(String, IconData)>[
  ('Dashboard', Icons.dashboard_outlined),
  ('Branches', Icons.apartment_outlined),
  ('HR/Admin accounts', Icons.admin_panel_settings_outlined),
  ('New joining', Icons.person_add_alt),
  ('Employees', Icons.groups_outlined),
  ('Attendance', Icons.fact_check_outlined),
  ('Shifts', Icons.schedule_outlined),
  ('Corrections & leave', Icons.edit_calendar_outlined),
  ('Service reports', Icons.description_outlined),
  ('Salary', Icons.payments_outlined),
  ('Branch transfers', Icons.swap_horiz),
  ('Announcements', Icons.campaign_outlined),
  ('Reports & downloads', Icons.download_outlined),
  ('Documents', Icons.folder_open_outlined),
  ('Relieving', Icons.logout),
  ('Settings', Icons.settings_outlined),
];

/// Side menu on wide screens (web, Windows); drawer on phones (Android).
class AdminShell extends StatefulWidget {
  const AdminShell({super.key});

  @override
  State<AdminShell> createState() => _AdminShellState();
}

class _AdminShellState extends State<AdminShell> {
  int _selected = 0;

  Widget _menu({required bool inDrawer}) {
    return Container(
      width: 260,
      color: EafsColors.ink,
      child: SafeArea(
        child: ListView(
          padding: const EdgeInsets.symmetric(vertical: EafsSpace.lg, horizontal: EafsSpace.md),
          children: [
            const Padding(
              padding: EdgeInsets.fromLTRB(8, 4, 8, 20),
              child: Text('EA&FS', style: TextStyle(color: Colors.white, fontSize: 18, fontWeight: FontWeight.w700)),
            ),
            for (var i = 0; i < adminModules.length; i++)
              ListTile(
                dense: true,
                minTileHeight: 40,
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                selected: i == _selected,
                selectedTileColor: const Color(0x2E14B8A6),
                leading: Icon(adminModules[i].$2, size: 20, color: i == _selected ? Colors.white : const Color(0xFFCBD5E1)),
                title: Text(
                  adminModules[i].$1,
                  style: TextStyle(color: i == _selected ? Colors.white : const Color(0xFFCBD5E1), fontSize: 13),
                ),
                onTap: () {
                  setState(() => _selected = i);
                  if (inDrawer) Navigator.of(context).pop();
                },
              ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final wide = MediaQuery.sizeOf(context).width >= 900;
    final page = Center(
      child: Text('${adminModules[_selected].$1} — coming in Phase 3',
          style: Theme.of(context).textTheme.titleMedium),
    );

    if (wide) {
      return Scaffold(body: Row(children: [_menu(inDrawer: false), Expanded(child: page)]));
    }
    return Scaffold(
      appBar: AppBar(title: Text(adminModules[_selected].$1)),
      drawer: Drawer(child: _menu(inDrawer: true)),
      body: page,
    );
  }
}
