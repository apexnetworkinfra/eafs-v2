import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

void main() => runApp(const EmployeeApp());

class EmployeeApp extends StatelessWidget {
  const EmployeeApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'EA&FS',
      debugShowCheckedModeBanner: false,
      theme: EafsTheme.light(),
      home: const EmployeeShell(),
    );
  }
}

/// Four tabs, as in the screen designs: Home, Attendance, Reports, Me.
/// Each tab is a placeholder until Phase 2 builds it.
class EmployeeShell extends StatefulWidget {
  const EmployeeShell({super.key});

  @override
  State<EmployeeShell> createState() => _EmployeeShellState();
}

class _EmployeeShellState extends State<EmployeeShell> {
  int _tab = 0;

  static const _titles = ['Home', 'Attendance', 'Reports', 'Me'];

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text(_titles[_tab])),
      body: Center(
        child: Padding(
          padding: const EdgeInsets.all(EafsSpace.xxl),
          child: Text(
            '${_titles[_tab]} — coming in Phase 2',
            style: Theme.of(context).textTheme.titleMedium,
          ),
        ),
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tab,
        onDestinationSelected: (i) => setState(() => _tab = i),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.home_outlined), selectedIcon: Icon(Icons.home), label: 'Home'),
          NavigationDestination(icon: Icon(Icons.calendar_month_outlined), selectedIcon: Icon(Icons.calendar_month), label: 'Attendance'),
          NavigationDestination(icon: Icon(Icons.description_outlined), selectedIcon: Icon(Icons.description), label: 'Reports'),
          NavigationDestination(icon: Icon(Icons.person_outline), selectedIcon: Icon(Icons.person), label: 'Me'),
        ],
      ),
    );
  }
}
