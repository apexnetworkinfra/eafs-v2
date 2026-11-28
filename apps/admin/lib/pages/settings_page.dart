import 'dart:convert';

import 'package:eafs_core/eafs_core.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

import 'company_settings.dart';

/// Settings. The Manager edits company, leave and attendance settings (stored in the database).
/// Push notifications: the Manager uploads the Firebase key once (stored encrypted).
class SettingsPage extends StatefulWidget {
  const SettingsPage({super.key, required this.session});
  final EafsSession session;

  @override
  State<SettingsPage> createState() => _SettingsPageState();
}

class _SettingsPageState extends State<SettingsPage> {
  Map<String, dynamic>? _push;
  bool _busy = false;

  bool get _manager => widget.session.user!.isManager;

  @override
  void initState() {
    super.initState();
    if (_manager) _load();
  }

  Future<void> _load() async {
    try {
      final r = await widget.session.api.get('/api/v1/push/status');
      if (mounted) setState(() => _push = Map<String, dynamic>.from(r as Map));
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  Future<void> _upload() async {
    final picked = await FilePicker.platform.pickFiles(type: FileType.custom, allowedExtensions: ['json'], withData: true);
    final file = picked?.files.single;
    if (file == null || file.bytes == null) return;
    setState(() => _busy = true);
    try {
      await widget.session.api.put('/api/v1/push/firebase', {'service_account': utf8.decode(file.bytes!)});
      if (mounted) showMessage(context, 'Firebase key saved. Phones will get alerts within a minute.');
      await _load();
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _remove() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => AlertDialog(
        title: const Text('Turn off push notifications?'),
        content: const Text('Phones stop getting alerts. In-app notifications keep working.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(d, true), child: const Text('Turn off')),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await widget.session.api.delete('/api/v1/push/firebase');
      await _load();
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final p = _push;
    final on = p?['configured'] == true;
    final devices = p?['devices'] is Map ? p!['devices'] as Map : const {};
    return ListView(padding: const EdgeInsets.all(EafsSpace.xxl), children: [
      const GwPageHeader(title: 'Settings', subtitle: 'Company-wide configuration.'),
      const SizedBox(height: EafsSpace.xl),
      if (_manager) ...[ManagerSettings(session: widget.session), const SizedBox(height: EafsSpace.lg)],
      GwSection(
        title: 'Push notifications',
        subtitle: 'Phone alerts for announcements, birthdays, holidays, corrections and payslips.',
        trailing: !_manager ? null : GwPill(on ? 'On' : 'Off', tone: on ? GwTone.success : GwTone.neutral, dot: true),
        child: !_manager
            ? Text('Only the Manager can set this up.', style: TextStyle(color: c.muted))
            : p == null
                ? const LinearProgressIndicator()
                : Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    if (on) ...[
                      InfoRow('Firebase project', '${p['project_id'] ?? ''}'),
                      InfoRow('Phones registered', '${devices['employee'] ?? 0} employee · ${devices['admin'] ?? 0} admin'),
                      InfoRow('Alerts sent (7 days)', '${p['sent_7_days'] ?? 0}'),
                      InfoRow('Key updated', fmtDate(p['updated_at'])),
                    ] else
                      Text('Upload the Firebase service-account key (.json). In Firebase: Project settings → Service accounts → Generate new private key.',
                          style: TextStyle(color: c.muted, height: 1.4)),
                    const SizedBox(height: 16),
                    Wrap(spacing: 8, runSpacing: 8, children: [
                      FilledButton.icon(
                        onPressed: _busy ? null : _upload,
                        icon: const Icon(Icons.upload_file),
                        label: Text(_busy ? 'Uploading…' : on ? 'Replace key' : 'Upload Firebase key'),
                      ),
                      if (on) OutlinedButton(onPressed: _remove, child: const Text('Turn off')),
                    ]),
                  ]),
      ),
    ]);
  }
}
