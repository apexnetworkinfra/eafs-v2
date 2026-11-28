import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

import 'shell.dart';

void main() => runApp(const EmployeeApp());

class EmployeeApp extends StatefulWidget {
  const EmployeeApp({super.key});

  @override
  State<EmployeeApp> createState() => _EmployeeAppState();
}

class _EmployeeAppState extends State<EmployeeApp> {
  final session = EafsSession();
  // Premium v2 (approved 28 Nov 2026): light by default; Profile › Appearance offers dark.
  final appearance = EafsAppearance(initial: ThemeMode.light);

  @override
  void initState() {
    super.initState();
    appearance.load();
    session.restore();
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: appearance,
      builder: (context, _) => MaterialApp(
      title: 'Grazetech Workforce',
      debugShowCheckedModeBanner: false,
      theme: EafsTheme.light(),
      darkTheme: EafsTheme.dark(),
      builder: (context, child) => UpdateNotice(apkName: 'grazetech-workforce.apk', child: child ?? const SizedBox()),
      themeMode: appearance.mode,
      home: ListenableBuilder(
        listenable: session,
        builder: (context, _) {
          if (session.restoring) {
            return const Scaffold(body: Center(child: CircularProgressIndicator()));
          }
          final user = session.user;
          if (user == null) {
            return LoginPage(
                session: session,
                title: 'Welcome',
                identifierLabel: 'Employee ID',
                identifierHint: 'As given by HR, e.g. GTTEST-001');
          }
          if (user.mustChangePassword) return ChangePasswordPage(session: session, firstLogin: true);
          if (!user.isEmployee) {
            return Scaffold(
              body: Center(
                child: Column(mainAxisSize: MainAxisSize.min, children: [
                  const EmptyState(
                      icon: Icons.desktop_windows_outlined,
                      title: 'Use the admin app',
                      message: 'Manager and HR/Admin accounts sign in at attendance.grazetech.in.'),
                  OutlinedButton(onPressed: session.logout, child: const Text('Sign out')),
                ]),
              ),
            );
          }
          return EmployeeShell(session: session, appearance: appearance);
        },
      ),
    ),
    );
  }
}
