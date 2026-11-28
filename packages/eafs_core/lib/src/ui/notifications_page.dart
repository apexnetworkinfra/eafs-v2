import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../format.dart';
import '../push/push.dart';
import '../theme/tokens.dart';
import '../widgets/brand.dart';
import '../widgets/common.dart';

IconData _icon(String kind) {
  if (kind.startsWith('ANNOUNCEMENT')) return Icons.campaign_outlined;
  if (kind.startsWith('BIRTHDAY')) return Icons.cake_outlined;
  if (kind.startsWith('HOLIDAY')) return Icons.beach_access_outlined;
  if (kind.startsWith('CORRECTION')) return Icons.history_outlined;
  if (kind.startsWith('PAYSLIP')) return Icons.receipt_long_outlined;
  if (kind.contains('REPORT') || kind.startsWith('TASK')) return Icons.description_outlined;
  return Icons.schedule_outlined;
}

GwTone _tone(String kind) {
  if (kind.startsWith('BIRTHDAY')) return GwTone.warning;
  if (kind.startsWith('HOLIDAY') || kind.startsWith('PAYSLIP')) return GwTone.success;
  if (kind.contains('REJECTED') || kind.startsWith('MISSED')) return GwTone.danger;
  return GwTone.brand;
}

/// Bell button with the unread count; opens the notifications list.
class NotificationBell extends StatefulWidget {
  const NotificationBell({super.key, required this.api, this.onDark = false});
  final EafsApiClient api;
  final bool onDark;

  @override
  State<NotificationBell> createState() => _NotificationBellState();
}

class _NotificationBellState extends State<NotificationBell> {
  int _unread = 0;

  @override
  void initState() {
    super.initState();
    _load();
    GwPush.received.addListener(_load);
  }

  @override
  void dispose() {
    GwPush.received.removeListener(_load);
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final d = await widget.api.get('/api/v1/notifications', query: {'limit': '1'}) as Map;
      if (mounted) setState(() => _unread = (d['unread_count'] as num?)?.toInt() ?? 0);
    } catch (_) {}
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return Semantics(
      label: _unread > 0 ? 'Notifications, $_unread unread' : 'Notifications',
      button: true,
      child: Material(
        color: widget.onDark ? Colors.white.withValues(alpha: .08) : c.surface,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14), side: BorderSide(color: widget.onDark ? Colors.white24 : c.border)),
        child: InkWell(
          borderRadius: BorderRadius.circular(14),
          onTap: () async {
            await Navigator.of(context).push(MaterialPageRoute(builder: (_) => NotificationsPage(api: widget.api)));
            _load();
          },
          child: SizedBox(
            width: 44,
            height: 44,
            child: Stack(alignment: Alignment.center, children: [
              Icon(Icons.notifications_none_rounded, color: widget.onDark ? Colors.white : c.text),
              if (_unread > 0)
                Positioned(
                  top: 6,
                  right: 6,
                  child: Container(
                    constraints: const BoxConstraints(minWidth: 17),
                    height: 17,
                    padding: const EdgeInsets.symmetric(horizontal: 4),
                    decoration: BoxDecoration(color: const Color(0xFFE5484D), borderRadius: BorderRadius.circular(9), border: Border.all(color: c.surface, width: 2)),
                    alignment: Alignment.center,
                    child: Text(_unread > 99 ? '99+' : '$_unread', style: const TextStyle(color: Colors.white, fontSize: 9.5, fontWeight: FontWeight.w700)),
                  ),
                ),
            ]),
          ),
        ),
      ),
    );
  }
}

class NotificationsPage extends StatefulWidget {
  const NotificationsPage({super.key, required this.api});
  final EafsApiClient api;

  @override
  State<NotificationsPage> createState() => _NotificationsPageState();
}

class _NotificationsPageState extends State<NotificationsPage> {
  List<Map<String, dynamic>>? _rows;
  int _snapshot = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await widget.api.get('/api/v1/notifications', query: {'limit': '50'}) as Map;
      if (mounted) {
        setState(() {
          _rows = (d['records'] as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();
          _snapshot = (d['snapshot_seq'] as num?)?.toInt() ?? 0;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() => _rows = const []);
        showMessage(context, e, error: true);
      }
    }
  }

  Future<void> _readAll() async {
    try {
      await widget.api.post('/api/v1/notifications/read-all', {'through_seq': _snapshot});
      await _load();
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final rows = _rows;
    final unread = rows?.any((r) => r['read_at'] == null) ?? false;
    return Scaffold(
      appBar: AppBar(title: const Text('Notifications'), actions: [
        if (unread) TextButton(onPressed: _readAll, child: const Text('Mark all read')),
      ]),
      body: rows == null
          ? const Center(child: CircularProgressIndicator())
          : RefreshIndicator(
              onRefresh: _load,
              child: rows.isEmpty
                  ? ListView(children: const [SizedBox(height: 120), EmptyState(icon: Icons.notifications_none, title: "You're all caught up")])
                  : ListView.separated(
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      itemCount: rows.length,
                      separatorBuilder: (_, __) => Divider(height: 1, color: c.border),
                      itemBuilder: (_, i) {
                        final r = rows[i];
                        final kind = '${r['kind']}';
                        final unreadRow = r['read_at'] == null;
                        return ListTile(
                          leading: GwIconTile(_icon(kind), tone: _tone(kind), size: 40),
                          title: Text('${r['message']}', style: TextStyle(fontWeight: unreadRow ? FontWeight.w700 : FontWeight.w500, fontSize: 14)),
                          subtitle: Text('${fmtDate(r['created_at'])} · ${fmtTime(r['created_at'])}', style: TextStyle(color: c.muted, fontSize: 12)),
                          trailing: unreadRow ? Container(width: 9, height: 9, decoration: BoxDecoration(color: c.accent, shape: BoxShape.circle)) : null,
                          onTap: unreadRow
                              ? () async {
                                  try {
                                    await widget.api.post('/api/v1/notifications/${r['id']}/read', {'read': true});
                                    await _load();
                                  } catch (_) {}
                                }
                              : null,
                        );
                      },
                    ),
            ),
    );
  }
}
