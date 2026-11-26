import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

import 'pages/attendance_page.dart';
import 'pages/home_page.dart';
import 'pages/me_page.dart';
import 'pages/reports_page.dart';

/// Four tabs, as in the screen designs: Home, Attendance, Reports, Me.
class EmployeeShell extends StatefulWidget {
  const EmployeeShell({super.key, required this.session});
  final EafsSession session;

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
      MePage(session: s),
    ];
    return Scaffold(
      body: SafeArea(child: IndexedStack(index: _tab, children: pages)),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tab,
        onDestinationSelected: (i) => setState(() => _tab = i),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.home_outlined), selectedIcon: Icon(Icons.home), label: 'Home'),
          NavigationDestination(
              icon: Icon(Icons.calendar_month_outlined), selectedIcon: Icon(Icons.calendar_month), label: 'Attendance'),
          NavigationDestination(
              icon: Icon(Icons.description_outlined), selectedIcon: Icon(Icons.description), label: 'Reports'),
          NavigationDestination(icon: Icon(Icons.person_outline), selectedIcon: Icon(Icons.person), label: 'Me'),
        ],
      ),
    );
  }
}
