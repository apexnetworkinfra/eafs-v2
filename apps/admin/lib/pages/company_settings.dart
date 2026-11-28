import 'package:eafs_core/eafs_core.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

/// Manager-only settings stored in the database: company (PDFs), leave numbers, attendance.
class ManagerSettings extends StatefulWidget {
  const ManagerSettings({super.key, required this.session});
  final EafsSession session;

  @override
  State<ManagerSettings> createState() => _ManagerSettingsState();
}

class _ManagerSettingsState extends State<ManagerSettings> {
  int _version = 0;

  EafsApiClient get _api => widget.session.api;

  Future<Map<String, dynamic>> _load() async => Map<String, dynamic>.from(await _api.get('/api/v1/settings') as Map);

  void _saved(String message) {
    showMessage(context, message);
    setState(() => _version++);
  }

  @override
  Widget build(BuildContext context) => AsyncView<Map<String, dynamic>>(
        key: ValueKey(_version),
        load: _load,
        builder: (context, data, _) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          _CompanyCard(api: _api, data: data, onSaved: _saved),
          const SizedBox(height: EafsSpace.lg),
          _LeaveCard(api: _api, data: data, onSaved: _saved),
          const SizedBox(height: EafsSpace.lg),
          _AttendanceCard(api: _api, data: data, onSaved: _saved),
          const SizedBox(height: EafsSpace.lg),
          _ExpenseLimitsCard(api: _api, data: data, onSaved: _saved),
          const SizedBox(height: EafsSpace.lg),
          _FaceSettingsCard(api: _api, data: data, onSaved: _saved),
          if (((data['history'] as List?) ?? const []).isNotEmpty) ...[
            const SizedBox(height: EafsSpace.sm),
            Text(
                'Last change: ${(data['history'] as List).first['key']} by ${(data['history'] as List).first['changed_by_name']}, '
                '${fmtDate((data['history'] as List).first['changed_at'])} ${fmtTime((data['history'] as List).first['changed_at'])}. Every save is logged.',
                style: TextStyle(fontSize: 12, color: context.gw.muted)),
          ],
        ]),
      );
}

Widget _saveButton(String label, bool busy, VoidCallback onPressed) => Align(
      alignment: Alignment.centerRight,
      child: FilledButton(
        style: FilledButton.styleFrom(minimumSize: const Size(0, kEafsMinTouch)),
        onPressed: busy ? null : onPressed,
        child: Text(busy ? 'Saving…' : label),
      ),
    );

class _CompanyCard extends StatefulWidget {
  const _CompanyCard({required this.api, required this.data, required this.onSaved});
  final EafsApiClient api;
  final Map<String, dynamic> data;
  final void Function(String) onSaved;

  @override
  State<_CompanyCard> createState() => _CompanyCardState();
}

class _CompanyCardState extends State<_CompanyCard> {
  late final Map company = widget.data['company'] as Map;
  late final _name = TextEditingController(text: '${company['name'] ?? ''}');
  late final _address = TextEditingController(text: '${company['address'] ?? ''}');
  late final _contact = TextEditingController(text: '${company['contact'] ?? ''}');
  bool _busy = false;

  bool get _logo => (widget.data['logo'] as Map?)?['present'] == true;

  Future<void> _run(Future<void> Function() action, String done) async {
    setState(() => _busy = true);
    try {
      await action();
      widget.onSaved(done);
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _upload() async {
    final picked = await FilePicker.platform.pickFiles(type: FileType.custom, allowedExtensions: ['png', 'jpg', 'jpeg'], withData: true);
    final file = picked?.files.single;
    if (file == null || file.bytes == null) return;
    final mime = (file.extension ?? '').toLowerCase() == 'png' ? 'image/png' : 'image/jpeg';
    await _run(() => widget.api.postBytes('/api/v1/settings/logo', file.bytes!, mime), 'Logo saved. New PDFs use it.');
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return GwSection(
      title: 'Company',
      subtitle: 'Shown on payslips, letters and reports. Empty fields use the Grazetech defaults.',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        TextField(controller: _name, maxLength: 150, decoration: const InputDecoration(labelText: 'Company name')),
        TextField(controller: _address, maxLength: 500, minLines: 1, maxLines: 3, decoration: const InputDecoration(labelText: 'Address')),
        TextField(controller: _contact, maxLength: 200, decoration: const InputDecoration(labelText: 'Contact line (phone · email · website)')),
        const SizedBox(height: EafsSpace.sm),
        Row(children: [
          Container(
            width: 96,
            height: 48,
            decoration: BoxDecoration(color: c.raised, borderRadius: BorderRadius.circular(EafsRadius.input), border: Border.all(color: c.border)),
            child: _logo
                ? FutureBuilder(
                    future: widget.api.getBytes('/api/v1/settings/logo'),
                    builder: (context, snap) => snap.hasData ? Image.memory(snap.data!, fit: BoxFit.contain) : const SizedBox())
                : Center(child: Text('No logo', style: TextStyle(fontSize: 12, color: c.muted))),
          ),
          const SizedBox(width: EafsSpace.md),
          OutlinedButton.icon(
            style: OutlinedButton.styleFrom(minimumSize: const Size(0, kEafsMinTouch)),
            onPressed: _busy ? null : _upload,
            icon: const Icon(Icons.image_outlined),
            label: Text(_logo ? 'Replace logo' : 'Upload PNG/JPG'),
          ),
          if (_logo)
            IconButton(
              tooltip: 'Remove logo',
              onPressed: _busy ? null : () => _run(() => widget.api.delete('/api/v1/settings/logo'), 'Logo removed'),
              icon: const Icon(Icons.delete_outline),
            ),
        ]),
        const SizedBox(height: EafsSpace.md),
        _saveButton('Save company', _busy, () => _run(
            () => widget.api.put('/api/v1/settings/company', {'name': _name.text.trim(), 'address': _address.text.trim(), 'contact': _contact.text.trim()}),
            'Company details saved')),
      ]),
    );
  }
}

class _LeaveCard extends StatefulWidget {
  const _LeaveCard({required this.api, required this.data, required this.onSaved});
  final EafsApiClient api;
  final Map<String, dynamic> data;
  final void Function(String) onSaved;

  @override
  State<_LeaveCard> createState() => _LeaveCardState();
}

class _LeaveCardState extends State<_LeaveCard> {
  late final int _year = toNum(widget.data['year']).toInt();
  late int _from = _year + 1;
  late final Map _now = widget.data['leave'] as Map;
  late final _cl = TextEditingController(text: fmtDays(_now['cl']).split(' ').first);
  late final _sl = TextEditingController(text: fmtDays(_now['sl']).split(' ').first);
  late final _el = TextEditingController(text: fmtDays(_now['el']).split(' ').first);
  late final _carry = TextEditingController(text: fmtDays(_now['el_carry_max']).split(' ').first);
  bool _busy = false;

  Widget _field(String label, TextEditingController c) => SizedBox(
        width: 150,
        child: TextField(controller: c, keyboardType: const TextInputType.numberWithOptions(decimal: true), decoration: InputDecoration(labelText: label)),
      );

  Future<void> _save() async {
    final values = [_cl, _sl, _el, _carry].map((c) => num.tryParse(c.text.trim())).toList();
    if (values.any((v) => v == null || v < 0)) {
      showMessage(context, 'Enter days as numbers, like 12 or 6.5.', error: true);
      return;
    }
    setState(() => _busy = true);
    try {
      await widget.api.post('/api/v1/settings/leave',
          {'from_year': _from, 'cl': values[0], 'sl': values[1], 'el': values[2], 'el_carry_max': values[3]});
      widget.onSaved('Leave numbers saved from $_from');
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final next = widget.data['leave_next'] as Map;
    return GwSection(
      title: 'Leave',
      subtitle: 'This year: CL ${fmtDays(_now['cl'])}, SL ${fmtDays(_now['sl'])}, EL ${fmtDays(_now['el'])}, carry up to ${fmtDays(_now['el_carry_max'])}. '
          'Next year: CL ${fmtDays(next['cl'])}, SL ${fmtDays(next['sl'])}, EL ${fmtDays(next['el'])}.',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Wrap(spacing: EafsSpace.md, runSpacing: EafsSpace.md, children: [
          _field('CL per year', _cl),
          _field('SL per year', _sl),
          _field('EL per year', _el),
          _field('EL carry-forward max', _carry),
          SizedBox(
            width: 150,
            child: DropdownButtonFormField<int>(
              initialValue: _from,
              decoration: const InputDecoration(labelText: 'From year'),
              items: [for (final y in [_year, _year + 1, _year + 2]) DropdownMenuItem(value: y, child: Text('$y'))],
              onChanged: (v) => setState(() => _from = v ?? _from),
            ),
          ),
        ]),
        const SizedBox(height: EafsSpace.sm),
        Text('Changes apply to balances from the chosen year onwards. Past years keep their numbers.',
            style: TextStyle(fontSize: 12, color: context.gw.muted)),
        const SizedBox(height: EafsSpace.md),
        _saveButton('Save leave', _busy, _save),
      ]),
    );
  }
}

class _AttendanceCard extends StatefulWidget {
  const _AttendanceCard({required this.api, required this.data, required this.onSaved});
  final EafsApiClient api;
  final Map<String, dynamic> data;
  final void Function(String) onSaved;

  @override
  State<_AttendanceCard> createState() => _AttendanceCardState();
}

class _AttendanceCardState extends State<_AttendanceCard> {
  late final Map a = widget.data['attendance'] as Map;
  late final _minutes = TextEditingController(text: '${a['punch_out_min_minutes'] ?? widget.data['env_punch_out_min_minutes'] ?? 5}');
  late final _radius = TextEditingController(text: '${a['default_geofence_m'] ?? 150}');
  late bool _transfers = a['branch_transfers_enabled'] == true;
  bool _busy = false;

  Future<void> _save() async {
    final minutes = int.tryParse(_minutes.text.trim());
    final radius = int.tryParse(_radius.text.trim());
    if (minutes == null || minutes < 0 || minutes > 240 || radius == null || radius < 20 || radius > 5000) {
      showMessage(context, 'Minutes must be 0–240 and radius 20–5000 metres.', error: true);
      return;
    }
    setState(() => _busy = true);
    try {
      await widget.api.put('/api/v1/settings/attendance',
          {'punch_out_min_minutes': minutes, 'default_geofence_m': radius, 'branch_transfers_enabled': _transfers});
      widget.onSaved('Attendance settings saved');
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => GwSection(
        title: 'Attendance',
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Wrap(spacing: EafsSpace.md, runSpacing: EafsSpace.md, children: [
            SizedBox(
              width: 240,
              child: TextField(
                  controller: _minutes,
                  keyboardType: TextInputType.number,
                  decoration: const InputDecoration(labelText: 'Punch-out allowed after (minutes)')),
            ),
            SizedBox(
              width: 240,
              child: TextField(
                  controller: _radius,
                  keyboardType: TextInputType.number,
                  decoration: const InputDecoration(labelText: 'Default office radius (metres)', helperText: 'Used when a branch location is saved without a radius')),
            ),
          ]),
          const SizedBox(height: EafsSpace.sm),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            value: _transfers,
            onChanged: (v) => setState(() => _transfers = v),
            title: const Text('Branch transfers'),
            subtitle: const Text('Allow the Manager to move employees to another branch from a date.'),
          ),
          const SizedBox(height: EafsSpace.sm),
          _saveButton('Save attendance', _busy, _save),
        ]),
      );
}

class _ExpenseLimitsCard extends StatefulWidget {
  const _ExpenseLimitsCard({required this.api, required this.data, required this.onSaved});
  final EafsApiClient api;
  final Map<String, dynamic> data;
  final void Function(String) onSaved;

  @override
  State<_ExpenseLimitsCard> createState() => _ExpenseLimitsCardState();
}

class _ExpenseLimitsCardState extends State<_ExpenseLimitsCard> {
  late final Map limits = ((widget.data['expenses'] as Map?)?['limits'] as Map?) ?? const {};
  late final Map<String, TextEditingController> _fields = {
    for (final k in expenseCategories.keys) k: TextEditingController(text: limits[k] == null ? '' : fmtDays(limits[k]).split(' ').first),
  };
  bool _busy = false;

  Future<void> _save() async {
    final out = <String, String?>{};
    for (final e in _fields.entries) {
      final t = e.value.text.trim().replaceAll(',', '');
      if (t.isEmpty) {
        out[e.key] = null;
        continue;
      }
      final v = num.tryParse(t);
      if (v == null || v <= 0) {
        showMessage(context, 'Limits must be amounts above 0, or empty for no limit.', error: true);
        return;
      }
      out[e.key] = v.toStringAsFixed(2);
    }
    setState(() => _busy = true);
    try {
      await widget.api.put('/api/v1/settings/expenses', {'limits': out});
      widget.onSaved('Expense limits saved');
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => GwSection(
        title: 'Expense claims',
        subtitle: 'Optional monthly limit per person for each category. Claims above it are still allowed but marked for HR.',
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Wrap(spacing: EafsSpace.md, runSpacing: EafsSpace.md, children: [
            for (final e in expenseCategories.entries)
              SizedBox(
                width: 150,
                child: TextField(
                  controller: _fields[e.key],
                  keyboardType: const TextInputType.numberWithOptions(decimal: true),
                  decoration: InputDecoration(labelText: '${e.value} / month', prefixText: '₹ ', hintText: 'No limit'),
                ),
              ),
          ]),
          const SizedBox(height: EafsSpace.md),
          _saveButton('Save limits', _busy, _save),
        ]),
      );
}

class _FaceSettingsCard extends StatefulWidget {
  const _FaceSettingsCard({required this.api, required this.data, required this.onSaved});
  final EafsApiClient api;
  final Map<String, dynamic> data;
  final void Function(String) onSaved;

  @override
  State<_FaceSettingsCard> createState() => _FaceSettingsCardState();
}

class _FaceSettingsCardState extends State<_FaceSettingsCard> {
  late final Map f = (widget.data['face'] as Map?) ?? const {};
  late bool _on = f['enabled'] == true;
  late String _strict = '${f['strictness'] ?? 'NORMAL'}';
  bool _busy = false;

  Future<void> _save() async {
    setState(() => _busy = true);
    try {
      await widget.api.put('/api/v1/settings/face', {'enabled': _on, 'strictness': _strict});
      widget.onSaved('Face check settings saved');
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return GwSection(
      title: 'Face check on punch-in',
      subtitle: 'Compares each punch-in selfie with the employee’s reference photo. It only flags for review; it never blocks a punch.',
      trailing: GwPill(f['models_installed'] == true ? 'Models installed' : 'Models missing', tone: f['models_installed'] == true ? GwTone.success : GwTone.warning),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          value: _on,
          onChanged: (v) => setState(() => _on = v),
          title: const Text('Face check'),
          subtitle: const Text('Only for employees who gave consent in the app. Face data is deleted on withdrawal or relieving.'),
        ),
        const SizedBox(height: EafsSpace.sm),
        Text('Match strictness', style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: c.muted)),
        const SizedBox(height: EafsSpace.sm),
        SegmentedButton<String>(
          segments: const [
            ButtonSegment(value: 'RELAXED', label: Text('Relaxed')),
            ButtonSegment(value: 'NORMAL', label: Text('Normal')),
            ButtonSegment(value: 'STRICT', label: Text('Strict')),
          ],
          selected: {_strict},
          onSelectionChanged: (v) => setState(() => _strict = v.first),
        ),
        const SizedBox(height: EafsSpace.sm),
        Text('Stricter means more mismatches to review; relaxed means fewer.', style: TextStyle(fontSize: 12, color: c.muted)),
        const SizedBox(height: EafsSpace.md),
        _saveButton('Save face check', _busy, _save),
      ]),
    );
  }
}
