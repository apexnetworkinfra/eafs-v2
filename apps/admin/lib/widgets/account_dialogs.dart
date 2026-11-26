import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

/// Body for PUT /api/v1/employees/{id}: the API needs the full account each time.
Map<String, dynamic> accountBody(Map<String, dynamic> a, {bool? active, String? password}) => {
      'name': a['name'],
      'email': a['email'],
      'role': a['role'],
      'active': active ?? (a['active'] == true),
      if (a['branch_id'] != null) 'branch_id': a['branch_id'],
      if (password != null) 'password': password,
    };

Future<bool> confirm(BuildContext context,
    {required String title, required String message, required String action, bool danger = false}) async {
  final ok = await showDialog<bool>(
    context: context,
    builder: (_) => AlertDialog(
      title: Text(title),
      content: Text(message),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
        FilledButton(
          style: FilledButton.styleFrom(
              minimumSize: const Size(0, 44), backgroundColor: danger ? EafsColors.dangerInk : EafsColors.primary),
          onPressed: () => Navigator.pop(context, true),
          child: Text(action),
        ),
      ],
    ),
  );
  return ok == true;
}

String? passwordProblem(String password, String confirmation) {
  if (password.length < 12) return 'The password must have at least 12 characters';
  if (password != confirmation) return 'The two passwords do not match';
  return null;
}

class CreateAccountDialog extends StatefulWidget {
  const CreateAccountDialog({super.key, required this.session, required this.role, required this.branches});
  final EafsSession session;
  final String role;
  final List<Map<String, dynamic>> branches;

  @override
  State<CreateAccountDialog> createState() => _CreateAccountDialogState();
}

class _CreateAccountDialogState extends State<CreateAccountDialog> {
  final _name = TextEditingController();
  final _email = TextEditingController();
  final _password = TextEditingController();
  final _confirm = TextEditingController();
  String? _branch;
  bool _busy = false;

  @override
  void dispose() {
    for (final c in [_name, _email, _password, _confirm]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    final problem = passwordProblem(_password.text, _confirm.text);
    if (_name.text.trim().isEmpty || _email.text.trim().isEmpty || _branch == null) {
      showMessage(context, 'Fill in the name, email and branch', error: true);
      return;
    }
    if (problem != null) {
      showMessage(context, problem, error: true);
      return;
    }
    setState(() => _busy = true);
    try {
      await widget.session.api.post('/api/v1/employees', {
        'name': _name.text.trim(),
        'email': _email.text.trim(),
        'role': widget.role,
        'active': true,
        'branch_id': _branch,
        'password': _password.text,
      });
      if (!mounted) return;
      showMessage(context, 'Account created. Share the email and temporary password with them privately.');
      Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('New HR/Admin account'),
      content: SizedBox(
        width: 440,
        child: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            TextField(controller: _name, decoration: const InputDecoration(labelText: 'Full name')),
            const SizedBox(height: 12),
            TextField(controller: _email, decoration: const InputDecoration(labelText: 'Email (used to sign in)')),
            const SizedBox(height: 12),
            DropdownButtonFormField<String>(
              initialValue: _branch,
              decoration: const InputDecoration(labelText: 'Branch'),
              items: [
                for (final b in widget.branches)
                  DropdownMenuItem(value: '${b['id']}', child: Text('${b['name']}')),
              ],
              onChanged: (v) => setState(() => _branch = v),
            ),
            const SizedBox(height: 12),
            TextField(
                controller: _password,
                obscureText: true,
                decoration: const InputDecoration(labelText: 'Temporary password (12+ characters)')),
            const SizedBox(height: 12),
            TextField(controller: _confirm, obscureText: true, decoration: const InputDecoration(labelText: 'Confirm password')),
          ]),
        ),
      ),
      actions: [
        TextButton(onPressed: _busy ? null : () => Navigator.pop(context, false), child: const Text('Cancel')),
        FilledButton(
            style: FilledButton.styleFrom(minimumSize: const Size(0, 44)),
            onPressed: _busy ? null : _save,
            child: Text(_busy ? 'Creating…' : 'Create account')),
      ],
    );
  }
}

class ResetPasswordDialog extends StatefulWidget {
  const ResetPasswordDialog({super.key, required this.session, required this.account});
  final EafsSession session;
  final Map<String, dynamic> account;

  @override
  State<ResetPasswordDialog> createState() => _ResetPasswordDialogState();
}

class _ResetPasswordDialogState extends State<ResetPasswordDialog> {
  final _password = TextEditingController();
  final _confirm = TextEditingController();
  bool _busy = false;

  @override
  void dispose() {
    _password.dispose();
    _confirm.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final problem = passwordProblem(_password.text, _confirm.text);
    if (problem != null) {
      showMessage(context, problem, error: true);
      return;
    }
    setState(() => _busy = true);
    try {
      await widget.session.api
          .put('/api/v1/employees/${widget.account['id']}', accountBody(widget.account, password: _password.text));
      if (!mounted) return;
      showMessage(context, 'Password reset. They are signed out everywhere and must use the new password.');
      Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text('Reset password · ${widget.account['name']}'),
      content: SizedBox(
        width: 420,
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          TextField(
              controller: _password, obscureText: true, decoration: const InputDecoration(labelText: 'New password (12+ characters)')),
          const SizedBox(height: 12),
          TextField(controller: _confirm, obscureText: true, decoration: const InputDecoration(labelText: 'Confirm password')),
        ]),
      ),
      actions: [
        TextButton(onPressed: _busy ? null : () => Navigator.pop(context, false), child: const Text('Cancel')),
        FilledButton(
            style: FilledButton.styleFrom(minimumSize: const Size(0, 44)),
            onPressed: _busy ? null : _save,
            child: Text(_busy ? 'Saving…' : 'Reset password')),
      ],
    );
  }
}
