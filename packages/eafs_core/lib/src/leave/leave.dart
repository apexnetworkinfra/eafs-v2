import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../format.dart';
import '../theme/tokens.dart';
import '../widgets/brand.dart';
import '../widgets/common.dart';

/// Step 6: leave and attendance-correction widgets shared by the employee and admin apps.

/// Bumped after any leave change so open screens (Leave tab, Home) reload.
final ValueNotifier<int> leaveChanged = ValueNotifier<int>(0);

final _random = math.Random.secure();

/// Random UUID v4 for Idempotency-Key headers (no extra package).
String newRequestKey() {
  final b = List<int>.generate(16, (_) => _random.nextInt(256));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  final h = b.map((x) => x.toRadixString(16).padLeft(2, '0')).join();
  return '${h.substring(0, 8)}-${h.substring(8, 12)}-${h.substring(12, 16)}-${h.substring(16, 20)}-${h.substring(20)}';
}

String isoDate(DateTime d) => '${d.year}-${two(d.month)}-${two(d.day)}';
DateTime? dateOnly(dynamic v) {
  final d = DateTime.tryParse('${v ?? ''}');
  return d == null ? null : DateTime(d.year, d.month, d.day);
}

const _months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
String _short(DateTime d) => '${d.day} ${_months[d.month - 1]}';

num toNum(dynamic v) => v is num ? v : (num.tryParse('${v ?? ''}') ?? 0);

/// 2 days · 1 day · 0.5 day
String fmtDays(dynamic value) {
  final n = toNum(value);
  final text = n == n.roundToDouble() ? '${n.round()}' : n.toStringAsFixed(1);
  return n == 1 || n == 0.5 ? '$text day' : '$text days';
}

const leaveKindNames = {'CL': 'Casual leave', 'SL': 'Sick leave', 'EL': 'Earned leave', 'LOP': 'Loss of pay'};
const leaveKindTones = {'CL': GwTone.brand, 'SL': GwTone.success, 'EL': GwTone.info, 'LOP': GwTone.neutral};

/// Kinds with a yearly balance (LOP has none and is unpaid).
const balanceKinds = ['CL', 'SL', 'EL'];

/// 30 Nov – 1 Dec · First half
String leaveSpan(Map r) {
  final s = dateOnly(r['start_date']);
  final e = dateOnly(r['end_date']);
  if (s == null || e == null) return '—';
  final half = switch ('${r['half']}') { 'FIRST' => ' · First half', 'SECOND' => ' · Second half', _ => '' };
  return (s == e ? _short(s) : '${_short(s)} – ${_short(e)}') + half;
}

/// Approved success, Pending warning, Rejected danger, Cancelled neutral.
GwTone statusTone(String status) => switch (status) {
      'APPROVED' => GwTone.success,
      'PENDING' => GwTone.warning,
      'REJECTED' => GwTone.danger,
      _ => GwTone.neutral,
    };

String statusLabel(String status) => status.isEmpty ? '' : status[0] + status.substring(1).toLowerCase();

/// One attendance-day status from the server, as a pill (Leave = info).
(String, GwTone) dayStatus(String s) => switch (s) {
      'PRESENT' => ('Present', GwTone.success),
      'WORKING' => ('Working', GwTone.brand),
      'HALF_DAY' => ('Half day', GwTone.warning),
      'SHORT_DAY' => ('Short day', GwTone.warning),
      'ABSENT' => ('Absent', GwTone.danger),
      'ON_LEAVE' => ('On leave', GwTone.info),
      'HOLIDAY' => ('Holiday', GwTone.neutral),
      'OFF' => ('Off', GwTone.neutral),
      'OFF_DAY_WORK' => ('Worked off day', GwTone.success),
      'INCOMPLETE' => ('Incomplete', GwTone.danger),
      _ => ('Not punched', GwTone.neutral),
    };

const correctionIssues = {
  'MISSING_IN': 'Missed punch in',
  'MISSING_OUT': 'Missed punch out',
  'INCORRECT_STATUS': 'Wrong status',
  'MISSING_ATTENDANCE': 'No attendance',
  'OTHER': 'Other',
};

/// Asks for a note. Returns null when cancelled.
Future<String?> askNote(BuildContext context,
    {required String title, required String action, bool required = false, String hint = 'Note (optional)', bool danger = false}) {
  final text = TextEditingController();
  return showDialog<String>(
    context: context,
    builder: (context) => StatefulBuilder(
      builder: (context, setState) => AlertDialog(
        title: Text(title),
        content: TextField(
          controller: text,
          autofocus: true,
          maxLength: 1000,
          minLines: 2,
          maxLines: 4,
          onChanged: (_) => setState(() {}),
          decoration: InputDecoration(hintText: required ? '$hint (required)' : hint),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Back')),
          FilledButton(
            style: danger ? FilledButton.styleFrom(backgroundColor: EafsColors.dangerInk) : null,
            onPressed: required && text.text.trim().isEmpty ? null : () => Navigator.pop(context, text.text.trim()),
            child: Text(action),
          ),
        ],
      ),
    ),
  );
}

// ------------------------------------------------------------------ balances

class _Ring extends CustomPainter {
  _Ring({required this.colour, required this.track, required this.value});
  final Color colour;
  final Color track;
  final double value;

  @override
  void paint(Canvas canvas, Size size) {
    final rect = (Offset.zero & size).deflate(4);
    final stroke = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 7
      ..strokeCap = StrokeCap.round;
    canvas.drawArc(rect, 0, math.pi * 2, false, stroke..color = track);
    if (value > 0) canvas.drawArc(rect, -math.pi / 2, math.pi * 2 * value.clamp(0, 1), false, stroke..color = colour);
  }

  @override
  bool shouldRepaint(_Ring old) => old.value != value || old.colour != colour || old.track != track;
}

/// Ring with "remaining of total" and the pending days under it.
class LeaveBalanceTile extends StatelessWidget {
  const LeaveBalanceTile(this.balance, {super.key});
  final Map<String, dynamic> balance;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final kind = '${balance['kind']}';
    final tone = leaveKindTones[kind] ?? GwTone.brand;
    final total = toNum(balance['total']);
    final left = toNum(balance['available']);
    final pending = toNum(balance['pending']);
    final carried = toNum(balance['carried_forward']);
    final label = fmtDays(left).split(' ').first;
    return EafsCard(
      padding: const EdgeInsets.symmetric(vertical: EafsSpace.md + 2, horizontal: EafsSpace.sm),
      child: Column(children: [
        SizedBox(
          width: 72,
          height: 72,
          child: CustomPaint(
            painter: _Ring(colour: tone.fg(context), track: tone.bg(context), value: total <= 0 ? 0 : left / total),
            child: Center(
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                Text(label, style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
                Text('of ${fmtDays(total).split(' ').first}', style: TextStyle(fontSize: 10, color: c.muted, fontWeight: FontWeight.w600)),
              ]),
            ),
          ),
        ),
        const SizedBox(height: EafsSpace.sm),
        Text('${leaveKindNames[kind]?.split(' ').first ?? kind} · $kind',
            style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700), textAlign: TextAlign.center),
        Text(pending > 0 ? '${fmtDays(pending)} pending' : 'left', style: TextStyle(fontSize: 11, color: pending > 0 ? GwTone.warning.fg(context) : c.muted)),
        if (carried > 0) Text('incl. ${fmtDays(carried).split(' ').first} carried', style: TextStyle(fontSize: 10.5, color: c.muted)),
      ]),
    );
  }
}

class LeaveBalanceRow extends StatelessWidget {
  LeaveBalanceRow(List all, {super.key}) : balances = all.where((b) => balanceKinds.contains((b as Map)['kind'])).toList();
  final List balances;

  @override
  Widget build(BuildContext context) => Row(children: [
        for (var i = 0; i < balances.length; i++) ...[
          if (i > 0) const SizedBox(width: EafsSpace.sm + 2),
          Expanded(child: LeaveBalanceTile(Map<String, dynamic>.from(balances[i] as Map))),
        ],
      ]);
}

/// Total available CL+SL+EL (home "Leave left").
num totalAvailable(List balances) =>
    balances.where((b) => balanceKinds.contains((b as Map)['kind'])).fold<num>(0, (s, b) => s + toNum((b as Map)['available']));

// ------------------------------------------------------------------ apply

/// Bottom sheet to apply for leave. Returns true when a request was sent.
Future<bool?> showApplyLeaveSheet(BuildContext context, EafsApiClient api) => showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      showDragHandle: true,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(EafsRadius.sheet))),
      builder: (_) => ApplyLeaveSheet(api: api),
    );

class ApplyLeaveSheet extends StatefulWidget {
  const ApplyLeaveSheet({super.key, required this.api});
  final EafsApiClient api;

  @override
  State<ApplyLeaveSheet> createState() => _ApplyLeaveSheetState();
}

class _ApplyLeaveSheetState extends State<ApplyLeaveSheet> {
  final _reason = TextEditingController();
  final String _key = newRequestKey(); // one key per sheet: a double tap or retry never makes two requests
  Map<String, dynamic>? _data;
  String _kind = 'CL';
  DateTime? _start;
  DateTime? _end;
  String _half = 'NONE';
  Map<String, dynamic>? _preview;
  String? _error;
  bool _busy = false;
  int _previewSeq = 0;

  @override
  void initState() {
    super.initState();
    widget.api.get('/api/v1/leave/me/balance').then((v) {
      if (mounted) setState(() => _data = Map<String, dynamic>.from(v as Map));
    }, onError: (Object e) {
      if (mounted) setState(() => _error = '$e');
    });
  }

  DateTime get _today {
    final d = dateOnly(_data?['server_date']);
    final n = DateTime.now();
    return d ?? DateTime(n.year, n.month, n.day);
  }

  Map<String, dynamic>? _balance(String kind) {
    for (final b in (_data?['balances'] as List?) ?? const []) {
      if ((b as Map)['kind'] == kind) return Map<String, dynamic>.from(b);
    }
    return null;
  }

  bool get _oneDay => _start != null && _end != null && _start == _end;

  Future<void> _pickDates() async {
    final first = _kind == 'SL' ? _today.subtract(Duration(days: toNum(_data?['rules']?['sl_backdate_days'] ?? 7).toInt())) : _today;
    final range = await showDateRangePicker(
      context: context,
      firstDate: first,
      lastDate: DateTime(_today.year + 1, 12, 31),
      initialDateRange: _start != null && _end != null && !_start!.isBefore(first) ? DateTimeRange(start: _start!, end: _end!) : null,
      helpText: 'Leave dates',
    );
    if (range == null) return;
    setState(() {
      _start = range.start;
      _end = range.end;
      if (!_oneDay) _half = 'NONE';
    });
    _refreshPreview();
  }

  Future<void> _refreshPreview() async {
    if (_start == null || _end == null) return;
    final seq = ++_previewSeq;
    try {
      final p = await widget.api.get('/api/v1/leave/preview', query: {
        'kind': _kind,
        'start_date': isoDate(_start!),
        'end_date': isoDate(_end!),
        'half': _oneDay ? _half : 'NONE',
      });
      if (mounted && seq == _previewSeq) setState(() => _preview = Map<String, dynamic>.from(p as Map));
    } catch (_) {
      if (mounted && seq == _previewSeq) setState(() => _preview = null);
    }
  }

  Future<void> _submit() async {
    if (_start == null || _end == null) {
      setState(() => _error = 'Choose the leave dates.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.api.post('/api/v1/leave/requests', {
        'kind': _kind,
        'start_date': isoDate(_start!),
        'end_date': isoDate(_end!),
        'half': _oneDay ? _half : 'NONE',
        'reason': _reason.text.trim(),
      }, _key);
      leaveChanged.value++;
      if (mounted) Navigator.pop(context, true);
    } on EafsApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final p = _preview;
    final left = p == null ? null : toNum(p['left_after']);
    return Padding(
      padding: EdgeInsets.fromLTRB(EafsSpace.xl, 0, EafsSpace.xl, MediaQuery.viewInsetsOf(context).bottom + EafsSpace.xl),
      child: SingleChildScrollView(
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
          Row(children: [
            const Expanded(child: Text('Apply leave', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800))),
            IconButton(tooltip: 'Close', onPressed: () => Navigator.pop(context), icon: const Icon(Icons.close)),
          ]),
          const SizedBox(height: EafsSpace.sm),
          Text('Type', style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: c.muted)),
          const SizedBox(height: EafsSpace.sm),
          Wrap(spacing: EafsSpace.sm, runSpacing: EafsSpace.sm, children: [
            for (final k in leaveKindNames.keys)
              ChoiceChip(
                label: Text(_data == null
                    ? k
                    : (k == 'LOP' ? 'LOP · unpaid' : '$k · ${fmtDays(_balance(k)?['available'] ?? 0).split(' ').first} left')),
                selected: _kind == k,
                onSelected: (_) {
                  setState(() {
                    _kind = k;
                    if (k != 'SL' && _start != null && _start!.isBefore(_today)) {
                      _start = null;
                      _end = null;
                      _preview = null;
                    }
                  });
                  _refreshPreview();
                },
              ),
          ]),
          const SizedBox(height: EafsSpace.lg),
          Text('Dates', style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: c.muted)),
          const SizedBox(height: EafsSpace.sm),
          OutlinedButton.icon(
            style: OutlinedButton.styleFrom(minimumSize: const Size.fromHeight(kEafsMinTouch), alignment: Alignment.centerLeft),
            onPressed: _data == null ? null : _pickDates,
            icon: const Icon(Icons.date_range_outlined),
            label: Text(_start == null
                ? 'Choose dates'
                : (_oneDay ? fmtDay(_start!) : '${fmtDay(_start!)}  →  ${fmtDay(_end!)}')),
          ),
          if (_kind == 'SL')
            Padding(
              padding: const EdgeInsets.only(top: EafsSpace.xs),
              child: Text('Sick leave can start up to 7 days back.', style: TextStyle(fontSize: 11.5, color: c.muted)),
            ),
          if (_oneDay) ...[
            const SizedBox(height: EafsSpace.lg),
            Text('Half day', style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: c.muted)),
            const SizedBox(height: EafsSpace.sm),
            SegmentedButton<String>(
              segments: const [
                ButtonSegment(value: 'NONE', label: Text('Full day')),
                ButtonSegment(value: 'FIRST', label: Text('First half')),
                ButtonSegment(value: 'SECOND', label: Text('Second half')),
              ],
              selected: {_half},
              onSelectionChanged: (v) {
                setState(() => _half = v.first);
                _refreshPreview();
              },
            ),
          ],
          const SizedBox(height: EafsSpace.lg),
          TextField(
            controller: _reason,
            maxLength: 1000,
            minLines: 2,
            maxLines: 4,
            decoration: const InputDecoration(labelText: 'Reason (optional)'),
          ),
          if (p != null)
            Container(
              padding: const EdgeInsets.all(EafsSpace.md),
              decoration: BoxDecoration(color: GwTone.info.bg(context), borderRadius: BorderRadius.circular(EafsRadius.input)),
              child: Row(children: [
                Icon(Icons.info_outline, size: 18, color: GwTone.info.fg(context)),
                const SizedBox(width: EafsSpace.sm),
                Expanded(
                  child: Text(
                    p['unpaid'] == true
                        ? '${fmtDays(p['days']).replaceFirst('day', 'working day')} · unpaid (Loss of pay)'
                        : '${fmtDays(p['days']).replaceFirst('day', 'working day')} · $_kind left after this: ${fmtDays(left ?? 0).split(' ').first}',
                    style: TextStyle(fontWeight: FontWeight.w600, color: (left ?? 0) < 0 ? GwTone.danger.fg(context) : GwTone.info.fg(context)),
                  ),
                ),
              ]),
            ),
          if (p != null)
            Padding(
              padding: const EdgeInsets.only(top: EafsSpace.xs),
              child: Text('Sundays and holidays are not counted.', style: TextStyle(fontSize: 11.5, color: c.muted)),
            ),
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(top: EafsSpace.md),
              child: Text(_error!, style: TextStyle(color: GwTone.danger.fg(context), fontWeight: FontWeight.w600)),
            ),
          const SizedBox(height: EafsSpace.lg),
          FilledButton(
            style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(kEafsMinTouch)),
            onPressed: _busy || _data == null ? null : _submit,
            child: Text(_busy ? 'Sending…' : 'Submit request'),
          ),
        ]),
      ),
    );
  }
}

// ------------------------------------------------------------------ cards

class _Avatar extends StatelessWidget {
  const _Avatar(this.name);
  final String name;

  @override
  Widget build(BuildContext context) {
    final parts = name.trim().split(RegExp(r'\s+')).where((p) => p.isNotEmpty).toList();
    final initials = parts.isEmpty ? '?' : parts.take(2).map((p) => p[0].toUpperCase()).join();
    return CircleAvatar(
      radius: 20,
      backgroundColor: context.gw.accentSoft,
      child: Text(initials, style: TextStyle(color: context.gw.accent, fontWeight: FontWeight.w700, fontSize: 13)),
    );
  }
}

/// Employee's own request: type, dates, days, status pill, approver note, Cancel when pending.
class LeaveRequestTile extends StatelessWidget {
  const LeaveRequestTile(this.request, {super.key, this.onCancel});
  final Map<String, dynamic> request;
  final VoidCallback? onCancel;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final r = request;
    final status = '${r['status']}';
    final kind = '${r['kind']}';
    final note = '${r['decision_note'] ?? ''}';
    return EafsCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          GwIconTile(Icons.event_note_outlined, tone: leaveKindTones[kind] ?? GwTone.brand, size: 40),
          const SizedBox(width: EafsSpace.md),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${leaveKindNames[kind] ?? kind} · ${fmtDays(r['days'])}', style: const TextStyle(fontWeight: FontWeight.w700)),
              Text(leaveSpan(r), style: TextStyle(fontSize: 12.5, color: c.muted)),
            ]),
          ),
          GwPill(statusLabel(status), tone: statusTone(status)),
        ]),
        if ('${r['reason'] ?? ''}'.isNotEmpty) ...[
          const SizedBox(height: EafsSpace.sm),
          Text('${r['reason']}', style: TextStyle(fontSize: 12.5, color: c.muted)),
        ],
        if (note.isNotEmpty) ...[
          const SizedBox(height: EafsSpace.sm),
          Text('${r['decided_by_name'] ?? 'HR'}: $note', style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: statusTone(status).fg(context))),
        ],
        if (onCancel != null)
          Align(
            alignment: Alignment.centerRight,
            child: TextButton.icon(
              style: TextButton.styleFrom(minimumSize: const Size(kEafsMinTouch, kEafsMinTouch)),
              onPressed: onCancel,
              icon: const Icon(Icons.close, size: 18),
              label: const Text('Cancel request'),
            ),
          ),
      ]),
    );
  }
}

/// Admin card: avatar, name, ID, branch, type, dates, days, reason, balance after approval, actions.
class LeaveApprovalCard extends StatelessWidget {
  const LeaveApprovalCard(this.request, {super.key, this.onApprove, this.onReject, this.onTap});
  final Map<String, dynamic> request;
  final VoidCallback? onApprove;
  final VoidCallback? onReject;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final r = request;
    final status = '${r['status']}';
    final kind = '${r['kind']}';
    return EafsCard(
      onTap: onTap,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          _Avatar('${r['employee_name'] ?? ''}'),
          const SizedBox(width: EafsSpace.md),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${r['employee_name'] ?? ''}', style: const TextStyle(fontWeight: FontWeight.w700)),
              Text([r['employee_code'], r['branch_name']].where((v) => v != null && '$v'.isNotEmpty).join(' · '),
                  style: TextStyle(fontSize: 12, color: c.muted)),
            ]),
          ),
          GwPill(statusLabel(status), tone: statusTone(status)),
        ]),
        const SizedBox(height: EafsSpace.md),
        Wrap(spacing: EafsSpace.sm, runSpacing: EafsSpace.xs, crossAxisAlignment: WrapCrossAlignment.center, children: [
          GwPill(kind, tone: leaveKindTones[kind] ?? GwTone.info),
          Text('${leaveSpan(r)} · ${fmtDays(r['days'])}', style: const TextStyle(fontWeight: FontWeight.w600)),
        ]),
        if ('${r['reason'] ?? ''}'.isNotEmpty) ...[
          const SizedBox(height: EafsSpace.sm),
          Text('"${r['reason']}"', style: TextStyle(fontSize: 13, color: c.muted)),
        ],
        if (r['balance_after'] != null) ...[
          const SizedBox(height: EafsSpace.sm),
          Text('Balance after approval: ${fmtDays(r['balance_after']).split(' ').first} $kind',
              style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: toNum(r['balance_after']) < 0 ? GwTone.danger.fg(context) : c.text)),
        ],
        if ('${r['decision_note'] ?? ''}'.isNotEmpty) ...[
          const SizedBox(height: EafsSpace.sm),
          Text('${r['decided_by_name'] ?? ''}: ${r['decision_note']}', style: TextStyle(fontSize: 12.5, color: c.muted)),
        ],
        if (onApprove != null || onReject != null) ...[
          const SizedBox(height: EafsSpace.md),
          _Actions(onApprove: onApprove, onReject: onReject),
        ],
      ]),
    );
  }
}

class _Actions extends StatelessWidget {
  const _Actions({this.onApprove, this.onReject, this.approveLabel = 'Approve'});
  final VoidCallback? onApprove;
  final VoidCallback? onReject;
  final String approveLabel;

  @override
  Widget build(BuildContext context) => Row(children: [
        if (onReject != null)
          Expanded(
            child: OutlinedButton.icon(
              style: OutlinedButton.styleFrom(minimumSize: const Size.fromHeight(kEafsMinTouch), foregroundColor: GwTone.danger.fg(context)),
              onPressed: onReject,
              icon: const Icon(Icons.close, size: 18),
              label: const Text('Reject'),
            ),
          ),
        if (onReject != null && onApprove != null) const SizedBox(width: EafsSpace.md),
        if (onApprove != null)
          Expanded(
            child: FilledButton.icon(
              style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(kEafsMinTouch)),
              onPressed: onApprove,
              icon: const Icon(Icons.check, size: 18),
              label: Text(approveLabel),
            ),
          ),
      ]);
}

/// Admin card for an attendance correction.
class CorrectionApprovalCard extends StatelessWidget {
  const CorrectionApprovalCard(this.request, {super.key, this.onApprove, this.onReject, this.onTap});
  final Map<String, dynamic> request;
  final VoidCallback? onApprove;
  final VoidCallback? onReject;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final r = request;
    final status = '${r['status']}';
    return EafsCard(
      onTap: onTap,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          _Avatar('${r['employee_name'] ?? ''}'),
          const SizedBox(width: EafsSpace.md),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${r['employee_name'] ?? ''}', style: const TextStyle(fontWeight: FontWeight.w700)),
              Text([r['employee_code'], r['branch_name']].where((v) => v != null && '$v'.isNotEmpty).join(' · '),
                  style: TextStyle(fontSize: 12, color: c.muted)),
            ]),
          ),
          GwPill(statusLabel(status), tone: statusTone(status)),
        ]),
        const SizedBox(height: EafsSpace.md),
        Wrap(spacing: EafsSpace.sm, runSpacing: EafsSpace.xs, crossAxisAlignment: WrapCrossAlignment.center, children: [
          GwPill(correctionIssues['${r['issue_type']}'] ?? '${r['issue_type']}', tone: GwTone.info),
          Text(fmtDate(r['attendance_date']), style: const TextStyle(fontWeight: FontWeight.w600)),
        ]),
        const SizedBox(height: EafsSpace.sm),
        Text('"${r['explanation'] ?? ''}"', style: TextStyle(fontSize: 13, color: c.muted)),
        if ('${r['rejection_reason'] ?? ''}'.isNotEmpty) ...[
          const SizedBox(height: EafsSpace.sm),
          Text('Reason: ${r['rejection_reason']}', style: TextStyle(fontSize: 12.5, color: c.muted)),
        ],
        if (onApprove != null || onReject != null) ...[
          const SizedBox(height: EafsSpace.md),
          _Actions(onApprove: onApprove, onReject: onReject, approveLabel: 'Approve…'),
        ],
      ]),
    );
  }
}

// ------------------------------------------------------------------ decisions (admin)

/// Approve / reject / cancel leave with the right note rules. Returns true on success.
Future<bool> decideLeave(BuildContext context, EafsApiClient api, Map request, String action) async {
  final name = '${request['employee_name'] ?? 'this employee'}';
  final note = switch (action) {
    'approve' => await askNote(context, title: 'Approve leave for $name?', action: 'Approve'),
    'reject' => await askNote(context,
        title: 'Reject leave for $name?', action: 'Reject', required: true, hint: 'Why is it rejected?', danger: true),
    _ => await askNote(context, title: 'Cancel this leave?', action: 'Cancel leave', danger: true),
  };
  if (note == null) return false;
  try {
    await api.post('/api/v1/leave/requests/${request['id']}/$action', {'note': note});
    leaveChanged.value++;
    if (context.mounted) showMessage(context, action == 'approve' ? 'Leave approved' : (action == 'reject' ? 'Leave rejected' : 'Leave cancelled'));
    return true;
  } catch (e) {
    if (context.mounted) showMessage(context, e, error: true);
    return false;
  }
}

/// Correction decision: approve as Full day / Half day / Leave (with a reason) or reject with a reason.
Future<bool> decideCorrection(BuildContext context, EafsApiClient api, Map request, bool approve) async {
  final name = '${request['employee_name'] ?? 'this employee'}';
  String outcome = 'FULL_DAY';
  if (approve) {
    final picked = await showDialog<String>(
      context: context,
      builder: (context) => SimpleDialog(
        title: Text('Approve correction for $name — mark ${fmtDate(request['attendance_date'])} as'),
        children: [
          for (final o in const [('FULL_DAY', 'Full day'), ('HALF_DAY', 'Half day'), ('LEAVE', 'Leave (unpaid)')])
            SimpleDialogOption(
              padding: const EdgeInsets.symmetric(horizontal: EafsSpace.xxl, vertical: EafsSpace.md + 2),
              onPressed: () => Navigator.pop(context, o.$1),
              child: Text(o.$2, style: const TextStyle(fontWeight: FontWeight.w600)),
            ),
        ],
      ),
    );
    if (picked == null) return false;
    outcome = picked;
  }
  if (!context.mounted) return false;
  final note = await askNote(context,
      title: approve ? 'Approval reason' : 'Reject correction for $name?',
      action: approve ? 'Approve' : 'Reject',
      required: true,
      hint: approve ? 'What did you verify?' : 'Why is it rejected?',
      danger: !approve);
  if (note == null) return false;
  try {
    final id = request['id'];
    if (approve) {
      final detail = await api.get('/api/v1/corrections/$id') as Map;
      await api.post('/api/v1/corrections/$id/approve', {
        'outcome': outcome,
        'reason': note,
        'expected_fingerprint': detail['fingerprint'],
        'expected_revision': request['revision'],
        'confirm': true,
      }, newRequestKey());
    } else {
      await api.post('/api/v1/corrections/$id/reject', {'expected_revision': request['revision'], 'reason': note, 'confirm': true}, newRequestKey());
    }
    leaveChanged.value++;
    if (context.mounted) showMessage(context, approve ? 'Correction approved' : 'Correction rejected');
    return true;
  } catch (e) {
    if (context.mounted) showMessage(context, e, error: true);
    return false;
  }
}

// ------------------------------------------------------------------ correction request (employee)

/// Day sheet: the day's attendance, any correction requests for it, and a form to request one.
Future<bool?> showCorrectionSheet(BuildContext context, EafsApiClient api,
        {required Map<String, dynamic> day, required List<Map<String, dynamic>> requests, required bool canRequest}) =>
    showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      showDragHandle: true,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(EafsRadius.sheet))),
      builder: (_) => _CorrectionSheet(api: api, day: day, requests: requests, canRequest: canRequest),
    );

class _CorrectionSheet extends StatefulWidget {
  const _CorrectionSheet({required this.api, required this.day, required this.requests, required this.canRequest});
  final EafsApiClient api;
  final Map<String, dynamic> day;
  final List<Map<String, dynamic>> requests;
  final bool canRequest;

  @override
  State<_CorrectionSheet> createState() => _CorrectionSheetState();
}

class _CorrectionSheetState extends State<_CorrectionSheet> {
  final _text = TextEditingController();
  final String _key = newRequestKey();
  String _issue = 'MISSING_OUT';
  String? _error;
  bool _busy = false;

  Future<void> _send() async {
    if (_text.text.trim().isEmpty) {
      setState(() => _error = 'Explain what happened so HR can check.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.api.post('/api/v1/corrections', {
        'attendance_date': '${widget.day['date']}'.substring(0, 10),
        'issue_type': _issue,
        'explanation': _text.text.trim(),
      }, _key);
      if (mounted) Navigator.pop(context, true);
    } on EafsApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final d = widget.day;
    final (label, tone) = dayStatus('${d['day_status']}');
    final day = dateOnly(d['date']);
    final leave = d['leave'] is Map ? d['leave'] as Map : null;
    return Padding(
      padding: EdgeInsets.fromLTRB(EafsSpace.xl, 0, EafsSpace.xl, MediaQuery.viewInsetsOf(context).bottom + EafsSpace.xl),
      child: SingleChildScrollView(
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
          Row(children: [
            Expanded(child: Text(day == null ? '—' : fmtDay(day), style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800))),
            IconButton(tooltip: 'Close', onPressed: () => Navigator.pop(context), icon: const Icon(Icons.close)),
          ]),
          EafsCard(
            child: Row(children: [
              Expanded(
                child: Text('In ${fmtTime(d['punched_in_at'])} · Out ${fmtTime(d['punched_out_at'])}'
                    '${leave != null ? ' · ${leave['kind']} leave' : ''}'),
              ),
              GwPill(label, tone: tone),
            ]),
          ),
          for (final r in widget.requests) ...[
            const SizedBox(height: EafsSpace.sm),
            EafsCard(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Expanded(child: Text('Correction: ${correctionIssues['${r['issue_type']}'] ?? r['issue_type']}', style: const TextStyle(fontWeight: FontWeight.w600))),
                  GwPill(statusLabel('${r['status']}'), tone: statusTone('${r['status']}')),
                ]),
                Text('Sent ${fmtDate(r['created_at'])}', style: TextStyle(fontSize: 12, color: c.muted)),
                if ('${r['rejection_reason'] ?? ''}'.isNotEmpty)
                  Text('HR: ${r['rejection_reason']}', style: TextStyle(fontSize: 12.5, color: GwTone.danger.fg(context))),
              ]),
            ),
          ],
          const SizedBox(height: EafsSpace.lg),
          if (!widget.canRequest)
            Text('Corrections can be requested only for days in this month, up to today.', style: TextStyle(color: c.muted))
          else ...[
            const Text('Request correction', style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
            const SizedBox(height: EafsSpace.sm),
            Text('What is wrong?', style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: c.muted)),
            const SizedBox(height: EafsSpace.sm),
            Wrap(spacing: EafsSpace.sm, runSpacing: EafsSpace.sm, children: [
              for (final e in correctionIssues.entries)
                ChoiceChip(label: Text(e.value), selected: _issue == e.key, onSelected: (_) => setState(() => _issue = e.key)),
            ]),
            const SizedBox(height: EafsSpace.md),
            TextField(
              controller: _text,
              maxLength: 4000,
              minLines: 2,
              maxLines: 5,
              decoration: const InputDecoration(labelText: 'Explain (required)', hintText: 'e.g. Forgot to punch out at 18:05'),
            ),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.only(bottom: EafsSpace.sm),
                child: Text(_error!, style: TextStyle(color: GwTone.danger.fg(context), fontWeight: FontWeight.w600)),
              ),
            FilledButton(
              style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(kEafsMinTouch)),
              onPressed: _busy ? null : _send,
              child: Text(_busy ? 'Sending…' : 'Send to HR'),
            ),
          ],
        ]),
      ),
    );
  }
}

// ------------------------------------------------------------------ employee balance card (admin)

/// Leave balance card for an employee's detail page. The Manager can adjust the balance.
class EmployeeLeaveCard extends StatefulWidget {
  const EmployeeLeaveCard({super.key, required this.api, required this.employeeId, required this.canAdjust});
  final EafsApiClient api;
  final String employeeId;
  final bool canAdjust;

  @override
  State<EmployeeLeaveCard> createState() => _EmployeeLeaveCardState();
}

class _EmployeeLeaveCardState extends State<EmployeeLeaveCard> {
  int _version = 0;

  Future<Map<String, dynamic>> _load() async =>
      Map<String, dynamic>.from(await widget.api.get('/api/v1/leave/employees/${widget.employeeId}/balance') as Map);

  Future<void> _adjust(int year) async {
    final done = await showDialog<bool>(
        context: context, builder: (_) => _AdjustDialog(api: widget.api, employeeId: widget.employeeId, year: year));
    if (done == true && mounted) {
      setState(() => _version++);
      showMessage(context, 'Leave balance adjusted');
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return EafsCard(
      child: AsyncView<Map<String, dynamic>>(
        key: ValueKey(_version),
        load: _load,
        builder: (context, data, _) {
          final adjustments = (data['adjustments'] as List?) ?? const [];
          return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Expanded(child: Text('Leave balance ${data['year']}', style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600))),
              if (widget.canAdjust)
                TextButton.icon(
                  onPressed: () => _adjust(toNum(data['year']).toInt()),
                  icon: const Icon(Icons.tune, size: 18),
                  label: const Text('Adjust balance'),
                ),
            ]),
            const SizedBox(height: EafsSpace.md),
            LeaveBalanceRow((data['balances'] as List?) ?? const []),
            for (final a in adjustments.take(5))
              Padding(
                padding: const EdgeInsets.only(top: EafsSpace.sm),
                child: Text(
                    '${toNum((a as Map)['days']) > 0 ? '+' : ''}${fmtDays(a['days'])} ${a['kind']} · ${a['reason']} · ${a['created_by_name'] ?? ''}, ${fmtDate(a['created_at'])}',
                    style: TextStyle(fontSize: 12.5, color: c.muted)),
              ),
          ]);
        },
      ),
    );
  }
}

class _AdjustDialog extends StatefulWidget {
  const _AdjustDialog({required this.api, required this.employeeId, required this.year});
  final EafsApiClient api;
  final String employeeId;
  final int year;

  @override
  State<_AdjustDialog> createState() => _AdjustDialogState();
}

class _AdjustDialogState extends State<_AdjustDialog> {
  final _days = TextEditingController();
  final _reason = TextEditingController();
  String _kind = 'EL';
  String? _error;
  bool _busy = false;

  Future<void> _save() async {
    final days = num.tryParse(_days.text.trim());
    if (days == null || days == 0 || (days * 2) % 1 != 0) {
      setState(() => _error = 'Enter days like 2, 0.5 or -1.');
      return;
    }
    if (_reason.text.trim().isEmpty) {
      setState(() => _error = 'Add a reason.');
      return;
    }
    setState(() => _busy = true);
    try {
      await widget.api.post('/api/v1/leave/adjustments',
          {'employee_id': widget.employeeId, 'year': widget.year, 'kind': _kind, 'days': days, 'reason': _reason.text.trim()});
      if (mounted) Navigator.pop(context, true);
    } on EafsApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text('Adjust leave balance (${widget.year})'),
        content: SizedBox(
          width: 360,
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            SegmentedButton<String>(
              segments: [for (final k in balanceKinds) ButtonSegment(value: k, label: Text(k))],
              selected: {_kind},
              onSelectionChanged: (v) => setState(() => _kind = v.first),
            ),
            const SizedBox(height: EafsSpace.md),
            TextField(
              controller: _days,
              keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
              decoration: const InputDecoration(labelText: 'Days to add (use minus to remove)', hintText: 'e.g. 3 or -1'),
            ),
            const SizedBox(height: EafsSpace.md),
            TextField(controller: _reason, maxLength: 1000, decoration: const InputDecoration(labelText: 'Reason (required)')),
            if (_error != null) Text(_error!, style: TextStyle(color: GwTone.danger.fg(context))),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
          FilledButton(onPressed: _busy ? null : _save, child: const Text('Save')),
        ],
      );
}

// ------------------------------------------------------------------ own leave (admin app)

/// HR/Admin and the Manager: own balance, own requests and Apply leave.
/// HR/Admin leave goes to the Manager; the Manager's own leave is approved automatically.
class MyLeavePage extends StatefulWidget {
  const MyLeavePage({super.key, required this.api, required this.userId, required this.isManager});
  final EafsApiClient api;
  final String userId;
  final bool isManager;

  @override
  State<MyLeavePage> createState() => _MyLeavePageState();
}

class _MyLeavePageState extends State<MyLeavePage> {
  int _version = 0;

  Future<Map<String, dynamic>> _load() async {
    final r = await Future.wait([
      widget.api.get('/api/v1/leave/me/balance'),
      widget.api.get('/api/v1/leave/requests', query: {'employee_id': widget.userId, 'limit': '50'}),
    ]);
    return {'balance': r[0], 'requests': r[1]};
  }

  Future<void> _apply() async {
    final sent = await showApplyLeaveSheet(context, widget.api);
    if (sent == true && mounted) {
      showMessage(context, widget.isManager ? 'Leave recorded (approved automatically)' : 'Leave request sent to the Manager');
      setState(() => _version++);
    }
  }

  Future<void> _cancel(Map<String, dynamic> r) async {
    try {
      await widget.api.post('/api/v1/leave/requests/${r['id']}/cancel', {});
      leaveChanged.value++;
      if (mounted) {
        showMessage(context, 'Leave cancelled');
        setState(() => _version++);
      }
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return Scaffold(
      appBar: AppBar(title: const Text('My leave')),
      floatingActionButton: FloatingActionButton.extended(
          onPressed: _apply, tooltip: 'Apply leave', icon: const Icon(Icons.add), label: const Text('Apply leave')),
      body: AsyncView<Map<String, dynamic>>(
        key: ValueKey(_version),
        load: _load,
        builder: (context, data, reload) {
          final balance = Map<String, dynamic>.from(data['balance'] as Map);
          final requests = ((data['requests'] as Map)['records'] as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();
          return RefreshIndicator(
            onRefresh: reload,
            child: ListView(padding: const EdgeInsets.fromLTRB(EafsSpace.xl, EafsSpace.lg, EafsSpace.xl, 96), children: [
              Text('Days left in ${balance['year']}', style: TextStyle(fontSize: 12.5, color: c.muted)),
              const SizedBox(height: EafsSpace.md),
              LeaveBalanceRow((balance['balances'] as List?) ?? const []),
              const SizedBox(height: EafsSpace.sm),
              Text(widget.isManager ? 'Your leave is approved automatically and logged.' : 'Your leave is approved by the Manager.',
                  style: TextStyle(fontSize: 12, color: c.muted)),
              const SizedBox(height: EafsSpace.xl),
              const Text('My requests', style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
              const SizedBox(height: EafsSpace.sm),
              if (requests.isEmpty)
                const EmptyState(icon: Icons.event_note_outlined, title: 'No leave yet', message: 'Tap Apply leave to add one.')
              else
                for (final r in requests)
                  Padding(
                    padding: const EdgeInsets.only(bottom: EafsSpace.sm + 2),
                    child: LeaveRequestTile(r,
                        onCancel: r['status'] == 'PENDING' || (widget.isManager && r['status'] == 'APPROVED') ? () => _cancel(r) : null),
                  ),
            ]),
          );
        },
      ),
    );
  }
}
