import 'package:eafs_core/eafs_core.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

import '../widgets/account_dialogs.dart';

const _docKinds = {
  'PHOTO': 'Employee photograph (required)',
  'RESUME': 'Resume',
  'EDUCATION': 'Educational certificate',
  'EXPERIENCE': 'Experience certificate',
  'OTHER': 'Other document',
};

/// Joining form: save as Draft any time; Complete validates required details and issues the
/// permanent Employee ID with a temporary password.
class JoiningFormPage extends StatefulWidget {
  const JoiningFormPage({super.key, required this.session, this.joiningId});
  final EafsSession session;
  final String? joiningId;

  @override
  State<JoiningFormPage> createState() => _JoiningFormPageState();
}

class _JoiningFormPageState extends State<JoiningFormPage> {
  final _c = <String, TextEditingController>{
    for (final k in [
      'name', 'father_name', 'mother_name', 'address', 'mobile', 'email', 'pan', 'aadhaar', 'designation',
      'previous_employer', 'experience', 'graduation_year', 'daily_rate',
    ])
      k: TextEditingController(),
  };
  String? _id;
  String? _branch;
  DateTime? _joiningDate;
  String _status = 'DRAFT';
  String? _employeeCode;
  List<Map<String, dynamic>> _documents = [];
  List<Map<String, dynamic>> _branches = [];
  bool _loading = true;
  bool _busy = false;

  bool get _manager => widget.session.user!.isManager;
  bool get _complete => _status == 'COMPLETE';

  @override
  void initState() {
    super.initState();
    _id = widget.joiningId;
    _load();
  }

  @override
  void dispose() {
    for (final c in _c.values) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final branches = await widget.session.api.get('/api/v1/branches/selection') as List;
      _branches = branches.map((e) => Map<String, dynamic>.from(e as Map)).toList();
      if (!_manager) _branch = widget.session.user!.branchId;
      if (_id != null) _fill(Map<String, dynamic>.from(await widget.session.api.get('/api/v1/joining/$_id') as Map));
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
    if (mounted) setState(() => _loading = false);
  }

  void _fill(Map<String, dynamic> r) {
    for (final e in _c.entries) {
      final v = r[e.key];
      e.value.text = v == null ? '' : '$v';
    }
    _branch = r['branch_id'] as String? ?? _branch;
    _joiningDate = r['joining_date'] == null ? null : DateTime.tryParse('${r['joining_date']}');
    _status = '${r['status']}';
    _employeeCode = r['employee_code'] as String?;
    _documents = List<Map<String, dynamic>>.from(((r['documents'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)));
  }

  Map<String, dynamic> _body() {
    String t(String k) => _c[k]!.text.trim();
    final body = <String, dynamic>{
      'name': t('name'),
      'father_name': t('father_name'),
      'mother_name': t('mother_name'),
      'address': t('address'),
      'mobile': t('mobile'),
      'email': t('email'),
      'pan': t('pan').toUpperCase(),
      'aadhaar': t('aadhaar'),
      'designation': t('designation'),
      'previous_employer': t('previous_employer'),
      'experience': t('experience'),
      'branch_id': _branch,
      'joining_date': _joiningDate == null
          ? null
          : '${_joiningDate!.year}-${two(_joiningDate!.month)}-${two(_joiningDate!.day)}',
      'graduation_year': int.tryParse(t('graduation_year')),
    };
    if (_manager) body['daily_rate'] = t('daily_rate').isEmpty ? null : num.tryParse(t('daily_rate'));
    return body;
  }

  Future<bool> _save({bool quiet = false}) async {
    setState(() => _busy = true);
    try {
      final api = widget.session.api;
      final r = _id == null
          ? await api.post('/api/v1/joining', _body())
          : await api.put('/api/v1/joining/$_id', _body());
      final row = Map<String, dynamic>.from(r as Map);
      _id = '${row['id']}';
      setState(() => _fill(row));
      if (!quiet && mounted) showMessage(context, _complete ? 'Employee record updated' : 'Saved as draft');
      return true;
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
      return false;
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _upload(String kind) async {
    if (_id == null && !await _save(quiet: true)) return;
    final picked = await FilePicker.platform.pickFiles(
      type: FileType.custom,
      allowedExtensions: kind == 'PHOTO' ? ['jpg', 'jpeg', 'png'] : ['jpg', 'jpeg', 'png', 'pdf'],
      withData: true,
    );
    final file = picked?.files.single;
    if (file == null || file.bytes == null) return;
    final ext = (file.extension ?? '').toLowerCase();
    final mime = ext == 'pdf' ? 'application/pdf' : (ext == 'png' ? 'image/png' : 'image/jpeg');
    setState(() => _busy = true);
    try {
      await widget.session.api.postBytes('/api/v1/joining/$_id/documents?kind=$kind', file.bytes!, mime);
      final row = Map<String, dynamic>.from(await widget.session.api.get('/api/v1/joining/$_id') as Map);
      setState(() => _fill(row));
      if (mounted) showMessage(context, '${_docKinds[kind]!.replaceAll(' (required)', '')} uploaded');
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _completeJoining() async {
    if (!await _save(quiet: true)) return;
    if (!mounted) return;
    final password = await showDialog<String>(context: context, builder: (_) => const _TemporaryPasswordDialog());
    if (password == null) return;
    setState(() => _busy = true);
    try {
      final row = Map<String, dynamic>.from(
          await widget.session.api.post('/api/v1/joining/$_id/complete', {'temporary_password': password}) as Map);
      setState(() => _fill(row));
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (_) => AlertDialog(
          title: const Text('Joining completed'),
          content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Text('Give the employee these sign-in details privately:'),
            const SizedBox(height: 14),
            InfoRow('Employee ID', _employeeCode ?? ''),
            const InfoRow('Password', 'The temporary password you just set'),
            const SizedBox(height: 10),
            const Text('They must change it the first time they sign in to the app.',
                style: TextStyle(color: EafsColors.muted)),
          ]),
          actions: [FilledButton(onPressed: () => Navigator.pop(context), child: const Text('Done'))],
        ),
      );
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _download(String path, String name, String mime) async {
    try {
      await saveAndOpen(await widget.session.api.getBytes(path), name, mime: mime);
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  Widget _field(String key, String label, {String? hint, int lines = 1, TextInputType? type, double width = 320}) =>
      SizedBox(
        width: width,
        child: TextField(
          controller: _c[key],
          maxLines: lines,
          keyboardType: type,
          decoration: InputDecoration(labelText: label, hintText: hint),
        ),
      );

  Widget _section(String title, List<Widget> children) => Padding(
        padding: const EdgeInsets.only(bottom: EafsSpace.xl),
        child: EafsCard(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(title, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
            const SizedBox(height: EafsSpace.lg),
            Wrap(spacing: 16, runSpacing: 16, children: children),
          ]),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final hasPhoto = _documents.any((d) => d['kind'] == 'PHOTO');
    return Scaffold(
      appBar: AppBar(
        title: Text(_id == null ? 'New joining form' : (_complete ? 'Employee · ${_employeeCode ?? ''}' : 'Joining draft')),
        actions: [
          if (_complete && _id != null)
            TextButton.icon(
              onPressed: () => _download('/api/v1/joining/$_id/id-card.pdf', 'id-card-${_employeeCode ?? _id}.pdf', 'application/pdf'),
              icon: const Icon(Icons.badge_outlined),
              label: const Text('ID card'),
            ),
          const SizedBox(width: 8),
        ],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : ListView(padding: const EdgeInsets.all(EafsSpace.xxl), children: [
              if (_complete)
                Padding(
                  padding: const EdgeInsets.only(bottom: EafsSpace.lg),
                  child: EafsCard(
                    child: Row(children: [
                      const Icon(Icons.verified, color: EafsColors.success),
                      const SizedBox(width: 10),
                      Expanded(
                          child: Text('Completed · Employee ID $_employeeCode. Changes here update the employee record.',
                              style: const TextStyle(fontWeight: FontWeight.w500))),
                    ]),
                  ),
                ),
              _section('Personal information', [
                _field('name', 'Employee name *'),
                _field('father_name', "Father's name"),
                _field('mother_name', "Mother's name"),
                _field('mobile', 'Mobile number *', hint: '10 digits', type: TextInputType.phone),
                _field('email', 'Email *', type: TextInputType.emailAddress),
                _field('pan', 'PAN *', hint: 'ABCDE1234F'),
                _field('aadhaar', 'Aadhaar *', hint: '12 digits', type: TextInputType.number),
                _field('address', 'Residential address', lines: 2, width: 656),
              ]),
              _section('Employment information', [
                SizedBox(
                  width: 320,
                  child: DropdownButtonFormField<String>(
                    initialValue: _branches.any((b) => '${b['id']}' == _branch) ? _branch : null,
                    decoration: const InputDecoration(labelText: 'Branch *'),
                    items: [
                      for (final b in _branches) DropdownMenuItem(value: '${b['id']}', child: Text('${b['name']}')),
                    ],
                    onChanged: _manager && !_complete ? (v) => setState(() => _branch = v) : null,
                  ),
                ),
                _field('designation', 'Designation'),
                SizedBox(
                  width: 320,
                  child: OutlinedButton(
                    style: OutlinedButton.styleFrom(alignment: Alignment.centerLeft, padding: const EdgeInsets.all(16)),
                    onPressed: () async {
                      final now = DateTime.now();
                      final d = await showDatePicker(
                          context: context,
                          firstDate: DateTime(now.year - 40),
                          lastDate: DateTime(now.year + 1),
                          initialDate: _joiningDate ?? now);
                      if (d != null) setState(() => _joiningDate = d);
                    },
                    child: Text(_joiningDate == null ? 'Joining date' : 'Joining date: ${fmtDate(_joiningDate)}'),
                  ),
                ),
                _field('previous_employer', 'Previous employer'),
                _field('graduation_year', 'Graduation / pass-out year', type: TextInputType.number),
                if (_manager) _field('daily_rate', 'Per-day salary rate (₹)', type: TextInputType.number),
                _field('experience', 'Work experience', lines: 2, width: 656),
              ]),
              EafsCard(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  const Text('Documents', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
                  const SizedBox(height: 4),
                  const Text('JPEG/PNG images or PDF, up to 5 MB each.', style: TextStyle(color: EafsColors.muted, fontSize: 12)),
                  const SizedBox(height: EafsSpace.md),
                  for (final d in _documents)
                    ListTile(
                      contentPadding: EdgeInsets.zero,
                      leading: Icon(d['mime'] == 'application/pdf' ? Icons.picture_as_pdf_outlined : Icons.image_outlined,
                          color: EafsColors.primary),
                      title: Text(_docKinds['${d['kind']}']?.replaceAll(' (required)', '') ?? '${d['kind']}'),
                      subtitle: Text('${((d['byte_size'] as num? ?? 0) / 1024).round()} KB'),
                      trailing: IconButton(
                        tooltip: 'Download',
                        icon: const Icon(Icons.download),
                        onPressed: () => _download('/api/v1/joining/$_id/documents/${d['id']}',
                            '${d['kind']}.${d['mime'] == 'application/pdf' ? 'pdf' : 'jpg'}', '${d['mime']}'),
                      ),
                    ),
                  const SizedBox(height: 8),
                  Wrap(spacing: 8, runSpacing: 8, children: [
                    for (final k in _docKinds.entries)
                      OutlinedButton.icon(
                        onPressed: _busy ? null : () => _upload(k.key),
                        icon: Icon(k.key == 'PHOTO' && hasPhoto ? Icons.check : Icons.upload_file, size: 18),
                        label: Text(k.key == 'PHOTO' && hasPhoto ? 'Replace photograph' : 'Upload ${k.value.replaceAll(' (required)', '').toLowerCase()}'),
                      ),
                  ]),
                ]),
              ),
              const SizedBox(height: EafsSpace.xl),
              Wrap(spacing: 12, runSpacing: 12, alignment: WrapAlignment.end, children: [
                OutlinedButton(
                  style: OutlinedButton.styleFrom(minimumSize: const Size(160, 48)),
                  onPressed: _busy ? null : () => _save(),
                  child: Text(_complete ? 'Save changes' : 'Save as draft'),
                ),
                if (!_complete)
                  FilledButton.icon(
                    style: FilledButton.styleFrom(minimumSize: const Size(220, 48)),
                    onPressed: _busy ? null : _completeJoining,
                    icon: const Icon(Icons.verified_outlined),
                    label: const Text('Complete & issue Employee ID'),
                  ),
              ]),
              const SizedBox(height: 8),
              if (!_complete)
                const Text('Required to complete: name, PAN, Aadhaar, mobile, email, branch and photograph.',
                    textAlign: TextAlign.end, style: TextStyle(color: EafsColors.muted, fontSize: 12)),
            ]),
    );
  }
}

class _TemporaryPasswordDialog extends StatefulWidget {
  const _TemporaryPasswordDialog();

  @override
  State<_TemporaryPasswordDialog> createState() => _TemporaryPasswordDialogState();
}

class _TemporaryPasswordDialogState extends State<_TemporaryPasswordDialog> {
  final _password = TextEditingController();
  final _confirm = TextEditingController();

  @override
  void dispose() {
    _password.dispose();
    _confirm.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Set a temporary password'),
      content: SizedBox(
        width: 420,
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          const Text('The employee signs in with their new Employee ID and this password, then must change it.',
              style: TextStyle(color: EafsColors.muted)),
          const SizedBox(height: 12),
          TextField(
              controller: _password, obscureText: true, decoration: const InputDecoration(labelText: 'Temporary password (12+ characters)')),
          const SizedBox(height: 12),
          TextField(controller: _confirm, obscureText: true, decoration: const InputDecoration(labelText: 'Confirm password')),
        ]),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
        FilledButton(
          style: FilledButton.styleFrom(minimumSize: const Size(0, 44)),
          onPressed: () {
            final problem = passwordProblem(_password.text, _confirm.text);
            if (problem != null) {
              showMessage(context, problem, error: true);
              return;
            }
            Navigator.pop(context, _password.text);
          },
          child: const Text('Complete joining'),
        ),
      ],
    );
  }
}
