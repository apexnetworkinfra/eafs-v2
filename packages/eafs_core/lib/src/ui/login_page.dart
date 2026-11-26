import 'package:flutter/material.dart';

import '../auth/session.dart';
import '../theme/tokens.dart';
import '../widgets/common.dart';

/// Shared sign-in screen. Employees use their Employee ID; Manager and HR/Admin use email.
class LoginPage extends StatefulWidget {
  const LoginPage({super.key, required this.session, required this.title, required this.identifierLabel,
    required this.identifierHint});
  final EafsSession session;
  final String title;
  final String identifierLabel;
  final String identifierHint;

  @override
  State<LoginPage> createState() => _LoginPageState();
}

class _LoginPageState extends State<LoginPage> {
  final _id = TextEditingController();
  final _password = TextEditingController();
  bool _busy = false;
  bool _hidden = true;

  @override
  void dispose() {
    _id.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_id.text.trim().isEmpty || _password.text.isEmpty) {
      showMessage(context, 'Enter your ${widget.identifierLabel.toLowerCase()} and password', error: true);
      return;
    }
    setState(() => _busy = true);
    try {
      await widget.session.login(_id.text, _password.text);
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(EafsSpace.xxl),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 400),
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                Center(
                  child: Container(
                    width: 64,
                    height: 64,
                    decoration: BoxDecoration(color: EafsColors.primary, borderRadius: BorderRadius.circular(20)),
                    child: const Icon(Icons.fingerprint, color: Colors.white, size: 34),
                  ),
                ),
                const SizedBox(height: EafsSpace.xl),
                Text(widget.title, textAlign: TextAlign.center,
                    style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w700, letterSpacing: -0.3)),
                const SizedBox(height: EafsSpace.sm),
                const Text('Grazetech Workforce', textAlign: TextAlign.center, style: TextStyle(color: EafsColors.muted)),
                const SizedBox(height: EafsSpace.xxxl),
                Text(widget.identifierLabel, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
                const SizedBox(height: 6),
                TextField(
                  controller: _id,
                  textInputAction: TextInputAction.next,
                  autofillHints: const [AutofillHints.username],
                  decoration: InputDecoration(hintText: widget.identifierHint),
                ),
                const SizedBox(height: EafsSpace.lg),
                const Text('Password', style: TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
                const SizedBox(height: 6),
                TextField(
                  controller: _password,
                  obscureText: _hidden,
                  autofillHints: const [AutofillHints.password],
                  onSubmitted: (_) => _submit(),
                  decoration: InputDecoration(
                    hintText: 'Your password',
                    suffixIcon: IconButton(
                      tooltip: _hidden ? 'Show password' : 'Hide password',
                      icon: Icon(_hidden ? Icons.visibility_outlined : Icons.visibility_off_outlined),
                      onPressed: () => setState(() => _hidden = !_hidden),
                    ),
                  ),
                ),
                const SizedBox(height: EafsSpace.xxl),
                FilledButton(
                  onPressed: _busy ? null : _submit,
                  child: _busy
                      ? const SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.5, color: Colors.white))
                      : const Text('Sign in'),
                ),
              ]),
            ),
          ),
        ),
      ),
    );
  }
}
