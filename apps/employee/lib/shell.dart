import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

import 'pages/attendance_page.dart';
import 'pages/documents_page.dart';
import 'pages/home_page.dart';
import 'pages/profile_page.dart';
import 'pages/reports_page.dart';

/// Five tabs from the design brief: Home, Attendance, Service Reports, Documents, Profile.
class EmployeeShell extends StatefulWidget {
  const EmployeeShell({super.key, required this.session, required this.appearance});
  final EafsSession session;
  final EafsAppearance appearance;

  @override
  State<EmployeeShell> createState() => _EmployeeShellState();
}

class _EmployeeShellState extends State<EmployeeShell> {
  int _tab = 0;

  @override
  Widget build(BuildContext context) {
    final s = widget.session;
    final pages = [
      HomePage(session: s, openReports: () => setState(() => _tab = 2), openAttendance: () => setState(() => _tab = 1)),
      AttendancePage(session: s),
      ReportsPage(session: s),
      DocumentsPage(session: s),
      ProfilePage(session: s, appearance: widget.appearance),
    ];
    return Scaffold(
      body: SafeArea(child: IndexedStack(index: _tab, children: pages)),
      bottomNavigationBar: DecoratedBox(
        decoration: BoxDecoration(border: Border(top: BorderSide(color: context.gw.border))),
        child: NavigationBar(
          selectedIndex: _tab,
          onDestinationSelected: (i) => setState(() => _tab = i),
          destinations: const [
            NavigationDestination(icon: Icon(Icons.home_outlined), selectedIcon: Icon(Icons.home), label: 'Home'),
            NavigationDestination(
                icon: Icon(Icons.event_available_outlined), selectedIcon: Icon(Icons.event_available), label: 'Attendance'),
            NavigationDestination(
                icon: Icon(Icons.description_outlined), selectedIcon: Icon(Icons.description), label: 'Reports'),
            NavigationDestination(icon: Icon(Icons.folder_outlined), selectedIcon: Icon(Icons.folder), label: 'Documents'),
            NavigationDestination(icon: Icon(Icons.person_outline), selectedIcon: Icon(Icons.person), label: 'Profile'),
          ],
        ),
      ),
    );
  }
}
