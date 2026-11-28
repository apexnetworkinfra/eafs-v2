import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

Future<List<Map<String, dynamic>>> branchChoices(EafsSession session) async {
  try {
    final rows = await session.api.get('/api/v1/branches/selection') as List;
    return rows.map((e) => Map<String, dynamic>.from(e as Map)).toList();
  } catch (_) {
    return const [];
  }
}

/// Branch picker: Manager can choose "All branches"; HR/Admin only sees their own branch.
class BranchScopeField extends StatelessWidget {
  const BranchScopeField({super.key, required this.branches, required this.value, required this.onChanged, required this.allowAll});
  final List<Map<String, dynamic>> branches;
  final String? value;
  final ValueChanged<String?> onChanged;
  final bool allowAll;

  @override
  Widget build(BuildContext context) => DropdownButtonFormField<String?>(
        initialValue: value,
        decoration: const InputDecoration(labelText: 'Who sees it'),
        items: [
          if (allowAll) const DropdownMenuItem<String?>(value: null, child: Text('All branches')),
          for (final b in branches) DropdownMenuItem<String?>(value: '${b['id']}', child: Text('${b['name']}')),
        ],
        onChanged: onChanged,
      );
}

/// Post news to everyone or one branch. Everyone in scope gets a notification.
class AdminAnnouncementsPage extends StatefulWidget {
  const AdminAnnouncementsPage({super.key, required this.session});
  final EafsSession session;

  @override
  State<AdminAnnouncementsPage> createState() => _AnnouncementsPageState();
}

class _AnnouncementsPageState extends State<AdminAnnouncementsPage> {
  Future<List<Map<String, dynamic>>> _load() async {
    final rows = await widget.session.api.get('/api/v1/announcements', query: {'limit': '200'}) as List;
    return rows.map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<void> _create(Future<void> Function() reload) async {
    final saved = await showDialog<bool>(context: context, builder: (_) => _AnnouncementDialog(session: widget.session));
    if (saved == true) await reload();
  }

  Future<void> _act(String action, Map<String, dynamic> a, Future<void> Function() reload) async {
    try {
      if (action == 'remove') {
        final ok = await showDialog<bool>(
          context: context,
          builder: (d) => AlertDialog(
            title: const Text('Remove announcement?'),
            content: Text('"${a['title']}" will no longer be shown to staff.'),
            actions: [
              TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('Cancel')),
              FilledButton(onPressed: () => Navigator.pop(d, true), child: const Text('Remove')),
            ],
          ),
        );
        if (ok != true) return;
        await widget.session.api.delete('/api/v1/announcements/${a['id']}');
        if (mounted) showMessage(context, 'Announcement removed.');
      } else {
        await widget.session.api.put('/api/v1/announcements/${a['id']}/pin', {'pinned': a['pinned'] != true});
      }
      await reload();
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final user = widget.session.user!;
    return AsyncView<List<Map<String, dynamic>>>(
      load: _load,
      builder: (context, rows, reload) => RefreshIndicator(
        onRefresh: reload,
        child: ListView(padding: const EdgeInsets.all(EafsSpace.xxl), children: [
          GwPageHeader(
            title: 'Announcements',
            subtitle: 'News, policies and events. Everyone in scope gets a notification.',
            actions: [FilledButton.icon(onPressed: () => _create(reload), icon: const Icon(Icons.add), label: const Text('New announcement'))],
          ),
          const SizedBox(height: EafsSpace.xl),
          if (rows.isEmpty)
            const EmptyState(icon: Icons.campaign_outlined, title: 'No announcements yet', message: 'Post the first one for your team.')
          else
            EafsCard(
              padding: EdgeInsets.zero,
              child: Column(children: [
                for (var i = 0; i < rows.length; i++) ...[
                  if (i > 0) const Divider(height: 1),
                  AnnouncementTile(
                    item: rows[i],
                    trailing: (user.isManager || rows[i]['branch_id'] == user.branchId)
                        ? PopupMenuButton<String>(
                            onSelected: (v) => _act(v, rows[i], reload),
                            itemBuilder: (_) => [
                              PopupMenuItem(value: 'pin', child: Text(rows[i]['pinned'] == true ? 'Unpin' : 'Pin to top')),
                              const PopupMenuItem(value: 'remove', child: Text('Remove')),
                            ],
                          )
                        : null,
                  ),
                ],
              ]),
            ),
        ]),
      ),
    );
  }
}

class _AnnouncementDialog extends StatefulWidget {
  const _AnnouncementDialog({required this.session});
  final EafsSession session;

  @override
  State<_AnnouncementDialog> createState() => _AnnouncementDialogState();
}

class _AnnouncementDialogState extends State<_AnnouncementDialog> {
  final _title = TextEditingController();
  final _body = TextEditingController();
  String _category = 'GENERAL';
  String? _branch;
  bool _pinned = false;
  DateTime? _until;
  bool _saving = false;
  List<Map<String, dynamic>> _branches = const [];

  @override
  void initState() {
    super.initState();
    final user = widget.session.user!;
    if (!user.isManager) _branch = user.branchId;
    branchChoices(widget.session).then((b) {
      if (mounted) setState(() => _branches = b);
    });
  }

  @override
  void dispose() {
    _title.dispose();
    _body.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (_title.text.trim().isEmpty) return showMessage(context, 'Enter a title.', error: true);
    setState(() => _saving = true);
    try {
      await widget.session.api.post('/api/v1/announcements', {
        'title': _title.text.trim(),
        'body': _body.text.trim(),
        'category': _category,
        'branch_id': _branch,
        'pinned': _pinned,
        if (_until != null) 'expires_on': '${_until!.year}-${two(_until!.month)}-${two(_until!.day)}',
      });
      if (mounted) {
        Navigator.pop(context, true);
        showMessage(context, 'Announcement posted and staff notified.');
      }
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return AlertDialog(
      title: const Text('New announcement'),
      content: SizedBox(
        width: 520,
        child: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            TextField(controller: _title, maxLength: 150, decoration: const InputDecoration(labelText: 'Title')),
            const SizedBox(height: 8),
            TextField(controller: _body, maxLength: 4000, minLines: 4, maxLines: 8, decoration: const InputDecoration(labelText: 'Message', alignLabelWithHint: true)),
            const SizedBox(height: 12),
            Wrap(spacing: 8, runSpacing: 8, children: [
              for (final k in const ['GENERAL', 'EVENT', 'POLICY', 'HOLIDAY', 'URGENT'])
                ChoiceChip(
                  label: Text(announcementCategory(k).$1),
                  avatar: Icon(announcementCategory(k).$2, size: 16),
                  selected: _category == k,
                  onSelected: (_) => setState(() => _category = k),
                ),
            ]),
            const SizedBox(height: 16),
            BranchScopeField(
              branches: _branches,
              value: _branch,
              allowAll: widget.session.user!.isManager,
              onChanged: (v) => setState(() => _branch = v),
            ),
            const SizedBox(height: 8),
            SwitchListTile(contentPadding: EdgeInsets.zero, value: _pinned, onChanged: (v) => setState(() => _pinned = v), title: const Text('Pin to top')),
            ListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Show until'),
              subtitle: Text(_until == null ? 'Always (until removed)' : fmtDate(_until), style: TextStyle(color: c.muted)),
              trailing: Row(mainAxisSize: MainAxisSize.min, children: [
                if (_until != null) IconButton(onPressed: () => setState(() => _until = null), icon: const Icon(Icons.close)),
                TextButton(
                  onPressed: () async {
                    final now = DateTime.now();
                    final d = await showDatePicker(context: context, initialDate: now, firstDate: now, lastDate: DateTime(now.year + 2));
                    if (d != null) setState(() => _until = d);
                  },
                  child: const Text('Choose'),
                ),
              ]),
            ),
          ]),
        ),
      ),
      actions: [
        TextButton(onPressed: _saving ? null : () => Navigator.pop(context, false), child: const Text('Cancel')),
        FilledButton(onPressed: _saving ? null : _save, child: Text(_saving ? 'Posting…' : 'Post')),
      ],
    );
  }
}
