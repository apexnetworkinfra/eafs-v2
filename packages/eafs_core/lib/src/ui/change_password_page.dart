import 'package:flutter/material.dart';

import '../auth/session.dart';
import '../theme/tokens.dart';
import '../widgets/common.dart';

/// Used for the mandatory first-login change and from Settings.
class ChangePasswordPage extends StatefulWidget {
  const ChangePasswordPage({super.key, required this.session, this.firstLogin = false});
  final EafsSession session;
  final bool firstLogin;

  @override
  State<ChangePasswordPage> createState() => _ChangePasswordPageState();
}

class _ChangePasswordPageState extends State<ChangePasswordPage> {
  final _current = TextEditingController();
  final _next = TextEditingController();
  final _confirm = TextEditingController();
  bool _busy = false;

  @override
  void dispose() {
    _current.dispose();
    _next.dispose();
    _confirm.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (_next.text.length < 12) {
      showMessage(context, 'The new password must have at least 12 characters', error: true);
      return;
    }
    if (_next.text != _confirm.text) {
      showMessage(context, 'The new password and confirmation do not match', error: true);
      return;
    }
    setState(() => _busy = true);
    try {
      await widget.session.changePassword(_current.text, _next.text, _confirm.text);
      if (!mounted) return;
      showMessage(context, 'Password changed');
      if (!widget.firstLogin) Navigator.of(context).pop();
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _field(String label, TextEditingController c) => Padding(
        padding: const EdgeInsets.only(bottom: EafsSpace.lg),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(label, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
          const SizedBox(height: 6),
          TextField(controller: c, obscureText: true),
        ]),
      );

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.firstLogin ? 'Set your password' : 'Change password'),
        actions: [
          if (widget.firstLogin)
            TextButton(onPressed: widget.session.logout, child: const Text('Sign out')),
        ],
      ),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 420),
            child: ListView(padding: const EdgeInsets.all(EafsSpace.xl), children: [
              if (widget.firstLogin)
                const Padding(
                  padding: EdgeInsets.only(bottom: EafsSpace.xl),
                  child: Text('For your security, replace the temporary password from HR before using the app.',
                      style: TextStyle(color: EafsColors.muted)),
                ),
              _field(widget.firstLogin ? 'Temporary password' : 'Current password', _current),
              _field('New password (at least 12 characters)', _next),
              _field('Confirm new password', _confirm),
              const SizedBox(height: EafsSpace.sm),
              FilledButton(
                onPressed: _busy ? null : _save,
                child: Text(_busy ? 'Saving…' : 'Save password'),
              ),
            ]),
          ),
        ),
      ),
    );
  }
}
