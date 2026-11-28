import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../files/save_file.dart';
import '../format.dart';
import '../leave/leave.dart';
import '../theme/tokens.dart';
import '../widgets/brand.dart';
import '../widgets/common.dart';
import '../widgets/premium.dart';

/// Expense claims shared by the employee and admin apps.

final ValueNotifier<int> expensesChanged = ValueNotifier<int>(0);

const expenseCategories = {'TRAVEL': 'Travel', 'FUEL': 'Fuel', 'FOOD': 'Food', 'LODGING': 'Lodging', 'PARTS': 'Parts', 'OTHER': 'Other'};
const expenseIcons = {
  'TRAVEL': Icons.directions_bus_outlined,
  'FUEL': Icons.local_gas_station_outlined,
  'FOOD': Icons.restaurant_outlined,
  'LODGING': Icons.hotel_outlined,
  'PARTS': Icons.build_outlined,
  'OTHER': Icons.receipt_long_outlined,
};

/// ₹ 1,200.50 (Indian grouping).
String inr(dynamic v) {
  if (v == null) return '—';
  final n = toNum(v);
  final whole = n.truncate().abs().toString();
  final last3 = whole.length > 3 ? whole.substring(whole.length - 3) : whole;
  var rest = whole.length > 3 ? whole.substring(0, whole.length - 3) : '';
  final parts = <String>[];
  while (rest.length > 2) {
    parts.insert(0, rest.substring(rest.length - 2));
    rest = rest.substring(0, rest.length - 2);
  }
  if (rest.isNotEmpty) parts.insert(0, rest);
  final paise = ((n.abs() - n.truncate().abs()) * 100).round();
  return '${n < 0 ? '−' : ''}₹ ${[...parts, last3].join(',')}${paise > 0 ? '.${two(paise)}' : ''}';
}

/// A picked bill: bytes + mime + name.
class PickedBill {
  const PickedBill(this.bytes, this.mime, this.name);
  final Uint8List bytes;
  final String mime;
  final String name;
}

/// Bottom sheet for a new claim. [pickBill] is supplied by the app (camera / gallery / PDF).
Future<bool?> showNewClaimSheet(BuildContext context, EafsApiClient api, Future<PickedBill?> Function(BuildContext) pickBill) =>
    showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      showDragHandle: true,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(EafsRadius.sheet))),
      builder: (_) => _NewClaim(api: api, pickBill: pickBill),
    );

class _NewClaim extends StatefulWidget {
  const _NewClaim({required this.api, required this.pickBill});
  final EafsApiClient api;
  final Future<PickedBill?> Function(BuildContext) pickBill;

  @override
  State<_NewClaim> createState() => _NewClaimState();
}

class _NewClaimState extends State<_NewClaim> {
  final _amount = TextEditingController();
  final _note = TextEditingController();
  final String _key = newRequestKey();
  DateTime _date = DateTime(DateTime.now().year, DateTime.now().month, DateTime.now().day);
  String _category = 'TRAVEL';
  PickedBill? _bill;
  String? _error;
  bool _busy = false;

  Future<void> _submit() async {
    final amount = num.tryParse(_amount.text.trim().replaceAll(',', ''));
    if (amount == null || amount <= 0) return setState(() => _error = 'Enter the amount in rupees.');
    if (_bill == null) return setState(() => _error = 'Attach a photo or PDF of the bill.');
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final r = await widget.api.post('/api/v1/expenses', {
        'claim_date': isoDate(_date),
        'category': _category,
        'amount': amount.toStringAsFixed(2),
        'note': _note.text.trim(),
        'bill_mime': _bill!.mime,
        'bill_base64': base64Encode(_bill!.bytes),
      }, _key) as Map;
      expensesChanged.value++;
      if (mounted) {
        if (r['over_limit'] == true) {
          showMessage(context, 'Claim sent. Note: it is above the monthly ${expenseCategories[_category]} limit, so HR will look closely.');
        }
        Navigator.pop(context, true);
      }
    } on EafsApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return Padding(
      padding: EdgeInsets.fromLTRB(EafsSpace.xl, 0, EafsSpace.xl, MediaQuery.viewInsetsOf(context).bottom + EafsSpace.xl),
      child: SingleChildScrollView(
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
          Row(children: [
            const Expanded(child: Text('New expense claim', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800))),
            IconButton(tooltip: 'Close', onPressed: () => Navigator.pop(context), icon: const Icon(Icons.close)),
          ]),
          Text('Category', style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: c.muted)),
          const SizedBox(height: EafsSpace.sm),
          Wrap(spacing: EafsSpace.sm, runSpacing: EafsSpace.sm, children: [
            for (final e in expenseCategories.entries)
              ChoiceChip(avatar: Icon(expenseIcons[e.key], size: 18), label: Text(e.value), selected: _category == e.key, onSelected: (_) => setState(() => _category = e.key)),
          ]),
          const SizedBox(height: EafsSpace.lg),
          Row(children: [
            Expanded(
              child: OutlinedButton.icon(
                style: OutlinedButton.styleFrom(minimumSize: const Size.fromHeight(kEafsMinTouch)),
                onPressed: () async {
                  final now = DateTime.now();
                  final d = await showDatePicker(context: context, firstDate: now.subtract(const Duration(days: 60)), lastDate: now, initialDate: _date);
                  if (d != null) setState(() => _date = d);
                },
                icon: const Icon(Icons.event_outlined),
                label: Text(fmtDay(_date)),
              ),
            ),
            const SizedBox(width: EafsSpace.md),
            Expanded(
              child: TextField(
                controller: _amount,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: const InputDecoration(labelText: 'Amount', prefixText: '₹ '),
              ),
            ),
          ]),
          const SizedBox(height: EafsSpace.md),
          TextField(controller: _note, maxLength: 1000, minLines: 1, maxLines: 3, decoration: const InputDecoration(labelText: 'Note (what was it for?)')),
          OutlinedButton.icon(
            style: OutlinedButton.styleFrom(minimumSize: const Size.fromHeight(kEafsMinTouch)),
            onPressed: () async {
              final b = await widget.pickBill(context);
              if (b != null) setState(() => _bill = b);
            },
            icon: Icon(_bill == null ? Icons.add_a_photo_outlined : Icons.check_circle_outline),
            label: Text(_bill == null ? 'Attach bill (photo or PDF)' : 'Bill: ${_bill!.name}'),
          ),
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(top: EafsSpace.md),
              child: Text(_error!, style: TextStyle(color: GwTone.danger.fg(context), fontWeight: FontWeight.w600)),
            ),
          const SizedBox(height: EafsSpace.lg),
          FilledButton(
            style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(kEafsMinTouch)),
            onPressed: _busy ? null : _submit,
            child: Text(_busy ? 'Sending…' : 'Send claim'),
          ),
          const SizedBox(height: EafsSpace.sm),
          Text('Approved claims are paid with that month’s salary.', textAlign: TextAlign.center, style: TextStyle(fontSize: 12, color: c.muted)),
        ]),
      ),
    );
  }
}

/// One claim: own list (employee) or approval card (admin).
class ExpenseClaimCard extends StatelessWidget {
  const ExpenseClaimCard(this.claim, {super.key, this.showPerson = false, this.onApprove, this.onReject, this.onCancel, this.onBill, this.onTap});
  final Map<String, dynamic> claim;
  final bool showPerson;
  final VoidCallback? onApprove;
  final VoidCallback? onReject;
  final VoidCallback? onCancel;
  final VoidCallback? onBill;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final r = claim;
    final status = '${r['status']}';
    final cat = '${r['category']}';
    return EafsCard(
      onTap: onTap,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          if (showPerson) GwAvatar('${r['employee_name'] ?? ''}', size: 40) else GwIconTile(expenseIcons[cat] ?? Icons.receipt_long_outlined, size: 40),
          const SizedBox(width: EafsSpace.md),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(showPerson ? '${r['employee_name'] ?? ''}' : '${expenseCategories[cat] ?? cat} · ${inr(r['amount'])}', style: const TextStyle(fontWeight: FontWeight.w700)),
              Text(
                  showPerson
                      ? [r['employee_code'], r['branch_name']].where((v) => v != null && '$v'.isNotEmpty).join(' · ')
                      : fmtDate(r['claim_date']),
                  style: TextStyle(fontSize: 12.5, color: c.muted)),
            ]),
          ),
          GwPill(statusLabel(status), tone: statusTone(status)),
        ]),
        if (showPerson) ...[
          const SizedBox(height: EafsSpace.md),
          Wrap(spacing: EafsSpace.sm, runSpacing: EafsSpace.xs, crossAxisAlignment: WrapCrossAlignment.center, children: [
            GwPill(expenseCategories[cat] ?? cat, tone: GwTone.info),
            Text('${inr(r['amount'])} · ${fmtDate(r['claim_date'])}', style: const TextStyle(fontWeight: FontWeight.w600)),
          ]),
        ],
        if ('${r['note'] ?? ''}'.isNotEmpty) ...[
          const SizedBox(height: EafsSpace.sm),
          Text('"${r['note']}"', style: TextStyle(fontSize: 13, color: c.muted)),
        ],
        if (r['over_limit'] == true) ...[
          const SizedBox(height: EafsSpace.sm),
          Row(children: [
            Icon(Icons.warning_amber_rounded, size: 16, color: GwTone.warning.fg(context)),
            const SizedBox(width: EafsSpace.xs),
            Expanded(
              child: Text(
                  'Above the monthly limit${r['monthly_limit'] != null ? ' (${inr(r['month_total'])} of ${inr(r['monthly_limit'])})' : ''}',
                  style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: GwTone.warning.fg(context))),
            ),
          ]),
        ],
        if ('${r['decision_note'] ?? ''}'.isNotEmpty) ...[
          const SizedBox(height: EafsSpace.sm),
          Text('${r['decided_by_name'] ?? ''}: ${r['decision_note']}', style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: statusTone(status).fg(context))),
        ],
        const SizedBox(height: EafsSpace.sm),
        Wrap(spacing: EafsSpace.sm, runSpacing: EafsSpace.sm, crossAxisAlignment: WrapCrossAlignment.center, children: [
          if (onBill != null)
            TextButton.icon(
                style: TextButton.styleFrom(minimumSize: const Size(0, kEafsMinTouch)),
                onPressed: onBill,
                icon: const Icon(Icons.receipt_outlined, size: 18),
                label: const Text('View bill')),
          if (onCancel != null)
            TextButton.icon(
                style: TextButton.styleFrom(minimumSize: const Size(0, kEafsMinTouch)),
                onPressed: onCancel,
                icon: const Icon(Icons.close, size: 18),
                label: const Text('Cancel claim')),
        ]),
        if (onApprove != null || onReject != null)
          Row(children: [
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
                  label: const Text('Approve'),
                ),
              ),
          ]),
      ]),
    );
  }
}

/// Shows the bill: images inline, PDFs saved and opened.
Future<void> showBill(BuildContext context, EafsApiClient api, Map claim) async {
  try {
    final bytes = await api.getBytes('/api/v1/expenses/${claim['id']}/bill');
    if (!context.mounted) return;
    if (claim['bill_mime'] == 'application/pdf') {
      await saveAndOpen(bytes, 'bill-${claim['id']}.pdf');
      return;
    }
    await showDialog<void>(
      context: context,
      builder: (context) => Dialog(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Row(children: [
            const SizedBox(width: EafsSpace.lg),
            Expanded(child: Text('Bill · ${inr(claim['amount'])}', style: const TextStyle(fontWeight: FontWeight.w700))),
            IconButton(tooltip: 'Download', onPressed: () => saveAndOpen(bytes, 'bill-${claim['id']}.jpg', mime: 'image/jpeg'), icon: const Icon(Icons.download_outlined)),
            IconButton(tooltip: 'Close', onPressed: () => Navigator.pop(context), icon: const Icon(Icons.close)),
          ]),
          Flexible(child: InteractiveViewer(child: Image.memory(bytes, fit: BoxFit.contain))),
        ]),
      ),
    );
  } catch (e) {
    if (context.mounted) showMessage(context, e, error: true);
  }
}

/// Approve / reject (note required) a claim. Returns true on success.
Future<bool> decideExpense(BuildContext context, EafsApiClient api, Map claim, bool approve) async {
  final name = '${claim['employee_name'] ?? 'this employee'}';
  final note = approve
      ? await askNote(context, title: 'Approve ${inr(claim['amount'])} for $name?', action: 'Approve')
      : await askNote(context, title: 'Reject claim from $name?', action: 'Reject', required: true, hint: 'Why is it rejected?', danger: true);
  if (note == null) return false;
  try {
    await api.post('/api/v1/expenses/${claim['id']}/${approve ? 'approve' : 'reject'}', {'note': note});
    expensesChanged.value++;
    if (context.mounted) showMessage(context, approve ? 'Claim approved · it will be paid with salary' : 'Claim rejected');
    return true;
  } catch (e) {
    if (context.mounted) showMessage(context, e, error: true);
    return false;
  }
}

/// Face-match consent card for the employee's Profile (India DPDP Act: purpose, consent, withdrawal).
class FaceConsentCard extends StatefulWidget {
  const FaceConsentCard({super.key, required this.api, required this.takePhoto});
  final EafsApiClient api;
  final Future<Uint8List?> Function(BuildContext) takePhoto;

  @override
  State<FaceConsentCard> createState() => _FaceConsentCardState();
}

class _FaceConsentCardState extends State<FaceConsentCard> {
  Map<String, dynamic>? _s;
  bool _busy = false;
  bool _agree = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final r = Map<String, dynamic>.from(await widget.api.get('/api/v1/face/me') as Map);
      if (mounted) setState(() => _s = r);
    } catch (_) {}
  }

  Future<void> _run(Future<void> Function() f, String done) async {
    setState(() => _busy = true);
    try {
      await f();
      await _load();
      if (mounted) showMessage(context, done);
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final s = _s;
    if (s == null) return const SizedBox();
    final consented = s['consent'] != null;
    final ref = s['reference'] as Map?;
    return EafsCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          const GwIconTile(Icons.face_retouching_natural_outlined, size: 40),
          const SizedBox(width: EafsSpace.md),
          const Expanded(child: Text('Face check on punch-in', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 15))),
          GwPill(consented ? 'Consent given' : 'Not given', tone: consented ? GwTone.success : GwTone.neutral),
        ]),
        const SizedBox(height: EafsSpace.sm),
        Text('${s['notice']}', style: TextStyle(fontSize: 12.5, color: c.muted, height: 1.4)),
        const SizedBox(height: EafsSpace.md),
        if (!consented) ...[
          CheckboxListTile(
            contentPadding: EdgeInsets.zero,
            value: _agree,
            onChanged: (v) => setState(() => _agree = v ?? false),
            title: const Text('I agree to the face check for attendance.'),
            controlAffinity: ListTileControlAffinity.leading,
          ),
          FilledButton(
            style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(kEafsMinTouch)),
            onPressed: !_agree || _busy
                ? null
                : () => _run(() => widget.api.post('/api/v1/face/me/consent', {'accept': true, 'notice_version': s['notice_version']}), 'Consent saved'),
            child: const Text('Give consent'),
          ),
        ] else ...[
          Text(
              ref == null
                  ? 'No reference photo yet. Take one, or ask HR to use your joining photo.'
                  : 'Reference photo: ${ref['source'] == 'JOINING' ? 'joining photo' : 'taken in the app'} · ${switch ('${ref['status']}') { 'READY' => 'ready', 'NO_FACE' => 'no face found, take a new one', _ => 'being prepared' }}',
              style: const TextStyle(fontWeight: FontWeight.w600)),
          const SizedBox(height: EafsSpace.sm),
          Wrap(spacing: EafsSpace.sm, runSpacing: EafsSpace.sm, children: [
            OutlinedButton.icon(
              style: OutlinedButton.styleFrom(minimumSize: const Size(0, kEafsMinTouch)),
              onPressed: _busy
                  ? null
                  : () async {
                      final photo = await widget.takePhoto(context);
                      if (photo == null) return;
                      await _run(() => widget.api.postBytes('/api/v1/face/me/reference', photo, 'image/jpeg'), 'Reference photo saved');
                    },
              icon: const Icon(Icons.photo_camera_outlined),
              label: Text(ref == null ? 'Take reference photo' : 'Retake photo'),
            ),
            TextButton(
              style: TextButton.styleFrom(minimumSize: const Size(0, kEafsMinTouch), foregroundColor: GwTone.danger.fg(context)),
              onPressed: _busy ? null : () => _run(() => widget.api.post('/api/v1/face/me/withdraw', {}), 'Consent withdrawn. Your face data was deleted.'),
              child: const Text('Withdraw consent'),
            ),
          ]),
        ],
      ]),
    );
  }
}
