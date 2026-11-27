import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';

import 'shell.dart';

void main() => runApp(const AdminApp());

class AdminApp extends StatefulWidget {
  const AdminApp({super.key});

  @override
  State<AdminApp> createState() => _AdminAppState();
}

class _AdminAppState extends State<AdminApp> {
  final session = EafsSession();

  @override
  void initState() {
    super.initState();
    session.restore();
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Grazetech Workforce Admin',
      debugShowCheckedModeBanner: false,
      theme: EafsTheme.light(),
      builder: (context, child) =>
          UpdateNotice(apkName: kIsWeb ? null : 'grazetech-workforce-admin.apk', child: child ?? const SizedBox()),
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
                title: 'Admin sign in',
                identifierLabel: 'Email',
                identifierHint: 'name@grazetech.in');
          }
          if (user.mustChangePassword) return ChangePasswordPage(session: session, firstLogin: true);
          if (!user.isAdmin) return _EmployeeAccount(session: session);
          return AdminShell(session: session);
        },
      ),
    );
  }
}

class _EmployeeAccount extends StatelessWidget {
  const _EmployeeAccount({required this.session});
  final EafsSession session;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Center(
        child: Padding(
          padding: const EdgeInsets.all(EafsSpace.xxl),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            const EmptyState(
                icon: Icons.phone_android,
                title: 'This is the admin app',
                message: 'Employees use the Grazetech Workforce mobile app to punch in, see attendance and payslips.'),
            OutlinedButton(onPressed: session.logout, child: const Text('Sign out')),
          ]),
        ),
      ),
    );
  }
}
