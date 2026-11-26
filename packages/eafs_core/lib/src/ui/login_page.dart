import 'package:flutter/material.dart';

import '../auth/session.dart';
import '../theme/tokens.dart';
import '../widgets/brand.dart';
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

  void _forgot() {
    showMessage(context, 'Ask your HR/Admin or Manager to reset your password. You will get a temporary password.');
  }

  Widget _form(BuildContext context) {
    final c = context.gw;
    final label = TextStyle(fontWeight: FontWeight.w600, fontSize: 13, color: c.text);
    return AutofillGroup(
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
        Text(widget.title, style: const TextStyle(fontSize: 26, fontWeight: FontWeight.w700, letterSpacing: -0.4)),
        const SizedBox(height: 6),
        Text('Sign in to Grazetech Workforce', style: TextStyle(color: c.muted, fontSize: 14)),
        const SizedBox(height: EafsSpace.xxxl),
        Text(widget.identifierLabel, style: label),
        const SizedBox(height: 6),
        TextField(
          controller: _id,
          textInputAction: TextInputAction.next,
          autofillHints: const [AutofillHints.username],
          decoration: InputDecoration(hintText: widget.identifierHint),
        ),
        const SizedBox(height: EafsSpace.lg),
        Row(children: [
          Expanded(child: Text('Password', style: label)),
          TextButton(
            style: TextButton.styleFrom(minimumSize: const Size(0, 36), padding: const EdgeInsets.symmetric(horizontal: 6)),
            onPressed: _forgot,
            child: const Text('Forgot password?', style: TextStyle(fontSize: 13)),
          ),
        ]),
        const SizedBox(height: 2),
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
        SizedBox(
          height: 52,
          child: FilledButton(
            onPressed: _busy ? null : _submit,
            child: _busy
                ? const SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.5, color: Colors.white))
                : const Text('Sign in'),
          ),
        ),
      ]),
    );
  }

  @override
  Widget build(BuildContext context) {
    final wide = MediaQuery.sizeOf(context).width >= 900;
    final form = ConstrainedBox(constraints: const BoxConstraints(maxWidth: 400), child: _form(context));
    if (wide) {
      return Scaffold(
        body: Row(children: [
          Expanded(
            child: Container(
              color: EafsColors.navy,
              padding: const EdgeInsets.all(48),
              child: Stack(children: [
                const Positioned(right: 0, top: 40, child: GwStars(width: 260, height: 150, opacity: .28)),
                Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  const Row(children: [GwLogo(size: 52), SizedBox(width: 14), GwWordmark(onDark: true)]),
                  const Spacer(),
                  const Text('One platform.\nConnected workforce.\nSmarter operations.',
                      style: TextStyle(color: Colors.white, fontSize: 34, fontWeight: FontWeight.w700, height: 1.2,
                          letterSpacing: -0.6)),
                  const SizedBox(height: 16),
                  const Text('Attendance, field service, HR documents and salary for every Grazetech branch.',
                      style: TextStyle(color: Color(0xFFA7B3C4), fontSize: 15, height: 1.5)),
                  const SizedBox(height: 40),
                  Text('Head Office · Tirunelveli    Branch Office · Bengaluru',
                      style: TextStyle(color: Colors.white.withValues(alpha: .55), fontSize: 12.5)),
                ]),
              ]),
            ),
          ),
          Expanded(
            child: Center(child: SingleChildScrollView(padding: const EdgeInsets.all(48), child: form)),
          ),
        ]),
      );
    }
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(EafsSpace.xxl),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              const Row(children: [GwLogo(size: 48), SizedBox(width: 12), GwWordmark()]),
              const SizedBox(height: 40),
              form,
            ]),
          ),
        ),
      ),
    );
  }
}
