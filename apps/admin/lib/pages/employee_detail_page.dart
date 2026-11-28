import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

import '../widgets/account_dialogs.dart';

const _categories = {
  'EXIT': ('Exit', DocCategory.exit, Icons.workspace_premium_outlined),
  'SERVICE': ('Service', DocCategory.service, Icons.description_outlined),
  'PAYROLL': ('Payroll', DocCategory.payroll, Icons.payments_outlined),
  'EMPLOYMENT': ('Employment', DocCategory.employment, Icons.badge_outlined),
  'JOINING': ('Joining', DocCategory.joining, Icons.folder_outlined),
};

/// Employee journey (joining → relieving), document vault and relieving.
class EmployeeDetailPage extends StatefulWidget {
  const EmployeeDetailPage({super.key, required this.session, required this.employee});
  final EafsSession session;
  final Map<String, dynamic> employee;

  @override
  State<EmployeeDetailPage> createState() => _EmployeeDetailPageState();
}

class _EmployeeDetailPageState extends State<EmployeeDetailPage> {
  int _version = 0;
  String? _category;

  String get _id => '${widget.employee['id']}';

  Future<Map<String, dynamic>> _load() async {
    final api = widget.session.api;
    final results = await Future.wait([
      api.get('/api/v2/employees/$_id/timeline'),
      api.get('/api/v2/employees/$_id/documents'),
    ]);
    return {'timeline': results[0], 'documents': results[1]};
  }

  Future<void> _download(Map<String, dynamic> doc) async {
    try {
      final bytes = await widget.session.api.getBytes('${doc['download']}');
      final mime = '${doc['mime'] ?? 'application/pdf'}';
      final ext = mime == 'image/jpeg' ? 'jpg' : 'pdf';
      final name = doc['number'] != null ? '${doc['number']}.$ext' : '${doc['kind']}-${doc['id']}.$ext';
      await saveAndOpen(bytes, name, mime: mime);
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  Future<void> _relieve(String name) async {
    final done = await showDialog<bool>(
        context: context,
        builder: (_) => _RelieveDialog(session: widget.session, employeeId: _id, name: name));
    if (done == true && mounted) {
      showMessage(context, 'Relieved. Relieving letter and experience certificate are ready.');
      setState(() => _version++);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text('${widget.employee['name']}')),
      body: AsyncView<Map<String, dynamic>>(
        key: ValueKey(_version),
        load: _load,
        builder: (context, data, reload) {
          final timeline = Map<String, dynamic>.from(data['timeline'] as Map);
          final person = Map<String, dynamic>.from(timeline['employee'] as Map);
          final events = List<Map<String, dynamic>>.from(
              (timeline['events'] as List).map((e) => Map<String, dynamic>.from(e as Map)));
          final docs = List<Map<String, dynamic>>.from(((data['documents'] as Map)['records'] as List)
              .map((e) => Map<String, dynamic>.from(e as Map)));
          final shown = _category == null ? docs : docs.where((d) => d['category'] == _category).toList();
          final status = '${person['status']}';
          return RefreshIndicator(
            onRefresh: reload,
            child: ListView(padding: const EdgeInsets.all(EafsSpace.xxl), children: [
              _Header(
                person: person,
                onRelieve: status == 'ACTIVE' ? () => _relieve('${person['name']}') : null,
                onResetPassword: status == 'ACTIVE'
                    ? () => showDialog(
                        context: context,
                        builder: (_) => ResetPasswordDialog(session: widget.session, account: widget.employee))
                    : null,
              ),
              const SizedBox(height: EafsSpace.xl),
              if (status == 'ACTIVE') ...[
                _LocationRuleCard(session: widget.session, employeeId: '${widget.employee['id']}'),
                const SizedBox(height: 16),
                _BirthDateCard(session: widget.session, employeeId: '${widget.employee['id']}'),
                const SizedBox(height: 16),
                _FaceCard(session: widget.session, employeeId: '${widget.employee['id']}'),
                const SizedBox(height: 16),
                if (person['role'] == null || person['role'] == 'EMPLOYEE')
                  EmployeeLeaveCard(
                      api: widget.session.api, employeeId: '${widget.employee['id']}', canAdjust: widget.session.user?.isManager ?? false),
                const SizedBox(height: EafsSpace.xl),
              ],
              EafsCard(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  const Text('Employee journey', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
                  const SizedBox(height: EafsSpace.lg),
                  if (events.isEmpty)
                    const Text('No journey events yet', style: TextStyle(color: EafsColors.muted))
                  else
                    for (var i = 0; i < events.length; i++) _JourneyStep(events[i], last: i == events.length - 1),
                ]),
              ),
              const SizedBox(height: EafsSpace.xl),
              Row(children: [
                const Expanded(child: Text('Documents', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700))),
                Text('${docs.length} total', style: const TextStyle(color: EafsColors.muted)),
              ]),
              const SizedBox(height: EafsSpace.md),
              Wrap(spacing: 8, runSpacing: 8, children: [
                ChoiceChip(label: const Text('All'), selected: _category == null, onSelected: (_) => setState(() => _category = null)),
                for (final entry in _categories.entries)
                  if (docs.any((d) => d['category'] == entry.key))
                    ChoiceChip(
                        label: Text(entry.value.$1),
                        selected: _category == entry.key,
                        onSelected: (_) => setState(() => _category = entry.key)),
              ]),
              const SizedBox(height: EafsSpace.md),
              if (shown.isEmpty)
                const EafsCard(child: Text('No documents in this category', style: TextStyle(color: EafsColors.muted)))
              else
                LayoutBuilder(builder: (context, c) {
                  final columns = c.maxWidth >= 900 ? 3 : (c.maxWidth >= 600 ? 2 : 1);
                  final width = (c.maxWidth - (columns - 1) * 12) / columns;
                  return Wrap(spacing: 12, runSpacing: 12, children: [
                    for (final d in shown) SizedBox(width: width, child: _DocCard(d, onDownload: () => _download(d))),
                  ]);
                }),
            ]),
          );
        },
      ),
    );
  }
}

class _Header extends StatelessWidget {
  const _Header({required this.person, this.onRelieve, this.onResetPassword});
  final Map<String, dynamic> person;
  final VoidCallback? onRelieve;
  final VoidCallback? onResetPassword;

  @override
  Widget build(BuildContext context) {
    final name = '${person['name']}';
    final status = '${person['status']}';
    return GwHero(
      leading: GwAvatar(name, size: 64),
      eyebrow: 'Employee',
      title: name,
      subtitle: '${person['employee_code'] ?? 'No Employee ID'} · ${person['branch_name'] ?? ''}',
      stats: [
        GwHeroStat(switch (status) { 'RELIEVED' => 'Relieved', 'INACTIVE' => 'Inactive', _ => 'Active' }, '',
            tone: status == 'ACTIVE' ? GwTone.success : GwTone.neutral),
      ],
      actions: [
        if (onResetPassword != null)
          OutlinedButton.icon(onPressed: onResetPassword, icon: const Icon(Icons.lock_reset, size: 18), label: const Text('Reset password')),
        if (onRelieve != null)
          OutlinedButton.icon(onPressed: onRelieve, icon: const Icon(Icons.logout, size: 18), label: const Text('Relieve employee')),
      ],
    );
  }
}

/// Face check on punch-in: consent and reference photo status; HR can use the New Joining photo.
class _FaceCard extends StatefulWidget {
  const _FaceCard({required this.session, required this.employeeId});
  final EafsSession session;
  final String employeeId;

  @override
  State<_FaceCard> createState() => _FaceCardState();
}

class _FaceCardState extends State<_FaceCard> {
  Map<String, dynamic>? _s;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final r = Map<String, dynamic>.from(await widget.session.api.get('/api/v1/face/employees/${widget.employeeId}') as Map);
      if (mounted) setState(() => _s = r);
    } catch (_) {}
  }

  Future<void> _useJoining() async {
    setState(() => _busy = true);
    try {
      await widget.session.api.post('/api/v1/face/employees/${widget.employeeId}/reference-from-joining', {});
      await _load();
      if (mounted) showMessage(context, 'Joining photo set as the face reference');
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
    final consent = s['consent'] != null;
    final ref = s['reference'] as Map?;
    return EafsCard(
      child: Row(children: [
        const GwIconTile(Icons.face_retouching_natural_outlined, size: 40),
        const SizedBox(width: EafsSpace.md),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Text('Face check', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
            Text(
                !consent
                    ? 'The employee has not given consent in the app. No face data is processed.'
                    : ref == null
                        ? 'Consent given. No reference photo yet.'
                        : 'Consent given · reference from ${ref['source'] == 'JOINING' ? 'joining photo' : 'the app'} · ${'${ref['status']}'.toLowerCase().replaceAll('_', ' ')}',
                style: TextStyle(fontSize: 12.5, color: c.muted)),
            if (s['enabled'] != true) Text('Face check is off in Settings.', style: TextStyle(fontSize: 12, color: c.muted)),
          ]),
        ),
        if (consent)
          OutlinedButton(
            style: OutlinedButton.styleFrom(minimumSize: const Size(0, kEafsMinTouch)),
            onPressed: _busy ? null : _useJoining,
            child: const Text('Use joining photo'),
          ),
      ]),
    );
  }
}

class _JourneyStep extends StatelessWidget {
  const _JourneyStep(this.e, {required this.last});
  final Map<String, dynamic> e;
  final bool last;

  Color get _colour => switch ('${e['kind']}') {
        'JOINING_FORM' => EafsColors.muted,
        'RESIGNATION' => EafsColors.warning,
        'RELIEVED' => EafsColors.exit,
        _ => EafsColors.primary,
      };

  @override
  Widget build(BuildContext context) {
    final docs = List<String>.from((e['documents'] as List?) ?? []);
    final detail = e['detail'] as String?;
    return IntrinsicHeight(
      child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        SizedBox(
          width: 28,
          child: Column(children: [
            Container(width: 14, height: 14, decoration: BoxDecoration(color: _colour, shape: BoxShape.circle)),
            if (!last) Expanded(child: Container(width: 2, color: EafsColors.primaryTint)),
          ]),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Padding(
            padding: const EdgeInsets.only(bottom: 18),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${e['title']}', style: const TextStyle(fontWeight: FontWeight.w600)),
              Text(fmtDate(e['date']), style: const TextStyle(color: EafsColors.muted, fontSize: 12)),
              if (detail != null) Text(detail, style: const TextStyle(fontSize: 13)),
              if (docs.isNotEmpty)
                Text(docs.join(' · '), style: TextStyle(color: _colour, fontSize: 12, fontWeight: FontWeight.w600)),
            ]),
          ),
        ),
      ]),
    );
  }
}

class _DocCard extends StatelessWidget {
  const _DocCard(this.d, {required this.onDownload});
  final Map<String, dynamic> d;
  final VoidCallback onDownload;

  @override
  Widget build(BuildContext context) {
    final cat = _categories['${d['category']}'] ?? ('Other', DocCategory.joining, Icons.description_outlined);
    final auto = d['source'] == 'AUTO';
    return EafsCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Container(
            width: 44,
            height: 44,
            decoration: BoxDecoration(color: cat.$2.tint, borderRadius: BorderRadius.circular(14)),
            child: Icon(cat.$3, color: cat.$2.ink),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${d['title']}', style: const TextStyle(fontWeight: FontWeight.w600)),
              const SizedBox(height: 2),
              Text([if (d['number'] != null) '${d['number']}', fmtDate(d['date'])].join(' · '),
                  style: const TextStyle(color: EafsColors.muted, fontSize: 12)),
            ]),
          ),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
            decoration: BoxDecoration(
                color: auto ? EafsColors.primarySoft : const Color(0xFFF1F5F9),
                borderRadius: BorderRadius.circular(999)),
            child: Text(auto ? 'Auto' : 'Uploaded',
                style: TextStyle(
                    fontSize: 11, fontWeight: FontWeight.w700, color: auto ? EafsColors.primary : EafsColors.body)),
          ),
        ]),
        const SizedBox(height: 12),
        SizedBox(
          width: double.infinity,
          child: OutlinedButton.icon(
              onPressed: onDownload, icon: const Icon(Icons.download, size: 18), label: const Text('Download')),
        ),
      ]),
    );
  }
}

class _RelieveDialog extends StatefulWidget {
  const _RelieveDialog({required this.session, required this.employeeId, required this.name});
  final EafsSession session;
  final String employeeId;
  final String name;

  @override
  State<_RelieveDialog> createState() => _RelieveDialogState();
}

class _RelieveDialogState extends State<_RelieveDialog> {
  DateTime? _resignation;
  DateTime? _lastDay;
  String _reason = 'RESIGNED';
  bool _idCard = false, _assets = false, _handover = false, _noSalary = false;
  final _remarks = TextEditingController();
  bool _busy = false;

  @override
  void dispose() {
    _remarks.dispose();
    super.dispose();
  }

  String _iso(DateTime d) => '${d.year}-${two(d.month)}-${two(d.day)}';

  Future<void> _pick(bool resignation) async {
    final now = DateTime.now();
    final picked = await showDatePicker(
        context: context,
        firstDate: DateTime(now.year - 3),
        lastDate: now,
        initialDate: (resignation ? _resignation : _lastDay) ?? now);
    if (picked != null) setState(() => resignation ? _resignation = picked : _lastDay = picked);
  }

  Future<void> _submit() async {
    if (_resignation == null || _lastDay == null) {
      showMessage(context, 'Choose the resignation date and last working day', error: true);
      return;
    }
    setState(() => _busy = true);
    try {
      await widget.session.api.post('/api/v2/employees/${widget.employeeId}/relieve', {
        'resignation_date': _iso(_resignation!),
        'last_working_day': _iso(_lastDay!),
        'reason': _reason,
        'internal_remarks': _remarks.text.trim(),
        'checklist': {'id_card_returned': _idCard, 'assets_returned': _assets, 'handover_completed': _handover},
        'final_salary_not_applicable': _noSalary,
      });
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _dateField(String label, DateTime? value, bool resignation) => Expanded(
        child: OutlinedButton(
          style: OutlinedButton.styleFrom(alignment: Alignment.centerLeft, padding: const EdgeInsets.all(14)),
          onPressed: () => _pick(resignation),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(label, style: const TextStyle(fontSize: 12, color: EafsColors.muted)),
            const SizedBox(height: 2),
            Text(value == null ? 'Choose date' : fmtDate(value), style: const TextStyle(fontWeight: FontWeight.w600)),
          ]),
        ),
      );

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text('Relieve ${widget.name}'),
      content: SizedBox(
        width: 480,
        child: SingleChildScrollView(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
            const Text('The relieving letter and experience certificate are generated automatically, '
                'and the employee can no longer sign in.', style: TextStyle(color: EafsColors.muted)),
            const SizedBox(height: EafsSpace.lg),
            Row(children: [
              _dateField('Resignation date', _resignation, true),
              const SizedBox(width: 12),
              _dateField('Last working day', _lastDay, false),
            ]),
            const SizedBox(height: EafsSpace.lg),
            DropdownButtonFormField<String>(
              initialValue: _reason,
              decoration: const InputDecoration(labelText: 'Reason (internal record)'),
              items: const [
                DropdownMenuItem(value: 'RESIGNED', child: Text('Resigned')),
                DropdownMenuItem(value: 'CONTRACT_ENDED', child: Text('Contract ended')),
                DropdownMenuItem(value: 'TERMINATED', child: Text('Terminated')),
              ],
              onChanged: (v) => setState(() => _reason = v ?? 'RESIGNED'),
            ),
            const SizedBox(height: EafsSpace.lg),
            const Text('Clearance checklist', style: TextStyle(fontWeight: FontWeight.w600)),
            CheckboxListTile(
                value: _idCard, onChanged: (v) => setState(() => _idCard = v ?? false),
                title: const Text('ID card returned'), contentPadding: EdgeInsets.zero),
            CheckboxListTile(
                value: _assets, onChanged: (v) => setState(() => _assets = v ?? false),
                title: const Text('Company assets and tools returned'), contentPadding: EdgeInsets.zero),
            CheckboxListTile(
                value: _handover, onChanged: (v) => setState(() => _handover = v ?? false),
                title: const Text('Work handover completed'), contentPadding: EdgeInsets.zero),
            const Divider(),
            CheckboxListTile(
                value: _noSalary, onChanged: (v) => setState(() => _noSalary = v ?? false),
                title: const Text('No salary is due for the final month'),
                subtitle: const Text('Leave unticked if the final salary has been marked Paid'),
                contentPadding: EdgeInsets.zero),
            TextField(
                controller: _remarks,
                maxLines: 2,
                decoration: const InputDecoration(labelText: 'Internal remarks (not printed)')),
          ]),
        ),
      ),
      actions: [
        TextButton(onPressed: _busy ? null : () => Navigator.of(context).pop(false), child: const Text('Cancel')),
        FilledButton(
          style: FilledButton.styleFrom(backgroundColor: EafsColors.exit, minimumSize: const Size(0, 44)),
          onPressed: _busy ? null : _submit,
          child: Text(_busy ? 'Relieving…' : 'Confirm & generate letters'),
        ),
      ],
    );
  }
}

/// Office: GPS + office radius. Field: GPS logged, no radius. Off: punch without GPS (selfie still taken).
class _LocationRuleCard extends StatefulWidget {
  const _LocationRuleCard({required this.session, required this.employeeId});
  final EafsSession session;
  final String employeeId;

  @override
  State<_LocationRuleCard> createState() => _LocationRuleCardState();
}

class _LocationRuleCardState extends State<_LocationRuleCard> {
  String? _rule;
  bool _saving = false;

  static const _help = {
    'OFFICE': 'Punch needs GPS. Outside the office radius it is allowed but marked "Out of range".',
    'FIELD': 'Punch needs GPS and the place is recorded, but there is no office radius check. For engineers at client sites.',
    'OFF': 'Punch without location. Only the selfie is taken. Use for staff where location is not needed.',
  };

  @override
  void initState() {
    super.initState();
    widget.session.api.get('/api/v1/employees/${widget.employeeId}/location-rule').then((r) {
      if (mounted) setState(() => _rule = '${(r as Map)['rule']}');
    }).catchError((_) {
      if (mounted) setState(() => _rule = 'OFFICE');
    });
  }

  Future<void> _set(String rule) async {
    final previous = _rule;
    setState(() {
      _rule = rule;
      _saving = true;
    });
    try {
      await widget.session.api.put('/api/v1/employees/${widget.employeeId}/location-rule', {'rule': rule});
      if (mounted) showMessage(context, 'Location rule saved. It applies from the next punch.');
    } catch (e) {
      if (mounted) {
        setState(() => _rule = previous);
        showMessage(context, e, error: true);
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return EafsCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          const Expanded(child: Text('Location rule', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600))),
          if (_saving) const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)),
        ]),
        const SizedBox(height: 12),
        if (_rule == null)
          const LinearProgressIndicator()
        else ...[
          SegmentedButton<String>(
            showSelectedIcon: false,
            segments: const [
              ButtonSegment(value: 'OFFICE', label: Text('Office'), icon: Icon(Icons.apartment_outlined)),
              ButtonSegment(value: 'FIELD', label: Text('Field'), icon: Icon(Icons.route_outlined)),
              ButtonSegment(value: 'OFF', label: Text('Off'), icon: Icon(Icons.location_off_outlined)),
            ],
            selected: {_rule!},
            onSelectionChanged: _saving ? null : (s) => _set(s.first),
          ),
          const SizedBox(height: 10),
          Text(_help[_rule] ?? '', style: TextStyle(fontSize: 13, color: c.muted)),
        ],
      ]),
    );
  }
}

/// Date of birth: used for the automatic birthday wish and the team birthday notice.
class _BirthDateCard extends StatefulWidget {
  const _BirthDateCard({required this.session, required this.employeeId});
  final EafsSession session;
  final String employeeId;

  @override
  State<_BirthDateCard> createState() => _BirthDateCardState();
}

class _BirthDateCardState extends State<_BirthDateCard> {
  DateTime? _dob;
  bool _loaded = false;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    widget.session.api.get('/api/v1/employees/${widget.employeeId}/birth-date').then((r) {
      if (mounted) setState(() {
        _dob = parseDate((r as Map)['date_of_birth']);
        _loaded = true;
      });
    }).catchError((_) {
      if (mounted) setState(() => _loaded = true);
    });
  }

  Future<void> _save(DateTime? value) async {
    setState(() => _saving = true);
    try {
      await widget.session.api.put('/api/v1/employees/${widget.employeeId}/birth-date', {
        'date_of_birth': value == null ? null : '${value.year}-${two(value.month)}-${two(value.day)}',
      });
      if (mounted) {
        setState(() => _dob = value);
        showMessage(context, value == null ? 'Date of birth removed.' : 'Date of birth saved. Birthday wishes are sent automatically.');
      }
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _pick() async {
    final picked = await showDatePicker(
      context: context,
      initialDate: _dob ?? DateTime(1995, 1, 1),
      firstDate: DateTime(1940),
      lastDate: DateTime(2015, 12, 31),
      initialEntryMode: DatePickerEntryMode.calendarOnly,
      helpText: 'Date of birth',
    );
    if (picked != null) await _save(picked);
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return EafsCard(
      child: Row(children: [
        const GwIconTile(Icons.cake_outlined, tone: GwTone.warning, size: 40),
        const SizedBox(width: 12),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Text('Date of birth', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
            const SizedBox(height: 2),
            Text(!_loaded ? 'Loading…' : _dob == null ? 'Not set. Add it to send automatic birthday wishes.' : fmtDate(_dob),
                style: TextStyle(fontSize: 13, color: c.muted)),
          ]),
        ),
        if (_saving)
          const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
        else ...[
          if (_dob != null) IconButton(tooltip: 'Remove', onPressed: () => _save(null), icon: const Icon(Icons.close)),
          FilledButton.tonal(onPressed: _loaded ? _pick : null, child: Text(_dob == null ? 'Add' : 'Change')),
        ],
      ]),
    );
  }
}
