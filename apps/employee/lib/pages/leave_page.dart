import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

/// Leave: real balances (12 CL, 6 SL, 12 EL a year), next holidays, own requests, Apply leave.
class LeavePage extends StatefulWidget {
  const LeavePage({super.key, required this.session});
  final EafsSession session;

  @override
  State<LeavePage> createState() => _LeavePageState();
}

class _LeavePageState extends State<LeavePage> {
  int _version = 0;

  @override
  void initState() {
    super.initState();
    leaveChanged.addListener(_changed);
  }

  @override
  void dispose() {
    leaveChanged.removeListener(_changed);
    super.dispose();
  }

  void _changed() {
    if (mounted) setState(() => _version++);
  }

  Future<Map<String, dynamic>> _load() async {
    final api = widget.session.api;
    final results = await Future.wait([
      api.get('/api/v1/leave/me/balance'),
      api.get('/api/v1/leave/requests', query: {'limit': '50'}),
    ]);
    return {'balance': results[0], 'requests': results[1]};
  }

  Future<void> _apply() async {
    final sent = await showApplyLeaveSheet(context, widget.session.api);
    if (sent == true && mounted) showMessage(context, 'Leave request sent to HR');
  }

  Future<void> _cancel(Map<String, dynamic> r) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Cancel this leave request?'),
        content: Text('${leaveKindNames[r['kind']] ?? r['kind']} · ${leaveSpan(r)}'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Keep')),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Cancel request')),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await widget.session.api.post('/api/v1/leave/requests/${r['id']}/cancel', {});
      leaveChanged.value++;
      if (mounted) showMessage(context, 'Leave request cancelled');
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return Scaffold(
      backgroundColor: c.page,
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _apply,
        tooltip: 'Apply leave',
        icon: const Icon(Icons.add),
        label: const Text('Apply leave'),
      ),
      body: AsyncView<Map<String, dynamic>>(
        key: ValueKey(_version),
        load: _load,
        builder: (context, data, reload) {
          final balance = Map<String, dynamic>.from(data['balance'] as Map);
          final requests = ((data['requests'] as Map)['records'] as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();
          final holidays = ((balance['upcoming_holidays'] as List?) ?? const []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
          return RefreshIndicator(
            onRefresh: reload,
            child: ListView(padding: const EdgeInsets.fromLTRB(EafsSpace.xl, EafsSpace.lg, EafsSpace.xl, 96), children: [
              const Text('Leave', style: TextStyle(fontSize: 24, fontWeight: FontWeight.w800, letterSpacing: -0.4)),
              Text('Days left in ${balance['year']}', style: TextStyle(fontSize: 12.5, color: c.muted)),
              const SizedBox(height: EafsSpace.lg),
              LeaveBalanceRow((balance['balances'] as List?) ?? const []),
              const SizedBox(height: EafsSpace.xl),
              Row(children: [
                const Expanded(child: Text('Upcoming holidays', style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700))),
                TextButton(
                  onPressed: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => HolidaysPage(api: widget.session.api))),
                  child: const Text('All holidays'),
                ),
              ]),
              if (holidays.isEmpty)
                EafsCard(child: Text('No holidays published yet.', style: TextStyle(color: c.muted)))
              else
                EafsCard(
                  padding: EdgeInsets.zero,
                  child: Column(children: [
                    for (var i = 0; i < holidays.length && i < 3; i++) ...[
                      if (i > 0) Divider(height: 1, color: c.border),
                      HolidayTile(item: holidays[i]),
                    ],
                  ]),
                ),
              const SizedBox(height: EafsSpace.xl),
              const Text('My requests', style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
              const SizedBox(height: EafsSpace.sm),
              if (requests.isEmpty)
                const EmptyState(icon: Icons.event_note_outlined, title: 'No leave requests yet', message: 'Tap Apply leave to send one to HR.')
              else
                for (final r in requests)
                  Padding(
                    padding: const EdgeInsets.only(bottom: EafsSpace.sm + 2),
                    child: LeaveRequestTile(r, onCancel: r['status'] == 'PENDING' ? () => _cancel(r) : null),
                  ),
            ]),
          );
        },
      ),
    );
  }
}
