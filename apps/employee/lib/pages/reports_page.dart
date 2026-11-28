import 'dart:io';
import 'dart:typed_data';

import 'package:eafs_core/eafs_core.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';
import 'package:uuid/uuid.dart';

const callTypes = <String, String>{
  'BREAKDOWN': 'Breakdown',
  'SERVICE': 'Service visit',
  'PREVENTIVE': 'Preventive',
  'INSTALLATION': 'Installation',
  'INSPECTION': 'Inspection',
  'OTHER': 'Other',
};

Map<String, dynamic> _details(Map<String, dynamic> r) =>
    r['details'] is Map ? Map<String, dynamic>.from(r['details'] as Map) : const {};

/// Own service reports. Flow: fill report → share/print PDF → customer signs on paper → upload the scan.
class ReportsPage extends StatefulWidget {
  const ReportsPage({super.key, required this.session});
  final EafsSession session;

  @override
  State<ReportsPage> createState() => _ReportsPageState();
}

class _ReportsPageState extends State<ReportsPage> {
  int _version = 0;

  Future<List<Map<String, dynamic>>> _load() async {
    final data = await widget.session.api.get('/api/v1/service-reports', query: {'limit': '50'}) as Map;
    return List<Map<String, dynamic>>.from((data['records'] as List).map((e) => Map<String, dynamic>.from(e as Map)));
  }

  Future<void> _openDetail(Map<String, dynamic> r) async {
    await Navigator.of(context).push(MaterialPageRoute(builder: (_) => ReportDetailPage(session: widget.session, report: r)));
    if (mounted) setState(() => _version++);
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
        backgroundColor: EafsColors.primary,
        foregroundColor: Colors.white,
        icon: const Icon(Icons.add),
        label: const Text('New report'),
        onPressed: () async {
          final saved = await Navigator.of(context)
              .push<Map<String, dynamic>>(MaterialPageRoute(builder: (_) => NewReportPage(session: widget.session)));
          if (saved != null && mounted) await _openDetail(saved);
        },
      ),
      body: AsyncView<List<Map<String, dynamic>>>(
        key: ValueKey(_version),
        load: _load,
        builder: (context, rows, reload) => RefreshIndicator(
          onRefresh: reload,
          child: ListView(padding: const EdgeInsets.fromLTRB(20, 20, 20, 96), children: [
            const Text('Service reports', style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700)),
            const SizedBox(height: 14),
            if (rows.isEmpty)
              const EmptyState(icon: Icons.description_outlined, title: 'No reports yet', message: 'Tap "New report" after a service visit.')
            else
              for (final r in rows)
                Padding(
                  padding: const EdgeInsets.only(bottom: 10),
                  child: EafsCard(
                    onTap: () => _openDetail(r),
                    child: Row(children: [
                      Expanded(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text(_details(r)['customer_name'] ?? '${r['reference']}', style: const TextStyle(fontWeight: FontWeight.w600)),
                          const SizedBox(height: 2),
                          Text('${r['reference']} · ${fmtDate(r['service_date'])}', style: TextStyle(color: c.muted, fontSize: 12.5)),
                          const SizedBox(height: 2),
                          Text('${r['issue']}', maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(color: c.muted, fontSize: 13)),
                        ]),
                      ),
                      const SizedBox(width: 10),
                      Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
                        GwPill(r['resolution_status'] == 'RESOLVED' ? 'Completed' : 'Pending',
                            tone: r['resolution_status'] == 'RESOLVED' ? GwTone.success : GwTone.warning),
                        const SizedBox(height: 6),
                        (r['signed_copies'] ?? 0) > 0
                            ? const GwPill('Signed', tone: GwTone.info)
                            : const GwPill('Sign pending', tone: GwTone.neutral),
                      ]),
                    ]),
                  ),
                ),
          ]),
        ),
      ),
    );
  }
}

/// One report: view, share and upload the customer-signed copy.
class ReportDetailPage extends StatefulWidget {
  const ReportDetailPage({super.key, required this.session, required this.report});
  final EafsSession session;
  final Map<String, dynamic> report;

  @override
  State<ReportDetailPage> createState() => _ReportDetailPageState();
}

class _ReportDetailPageState extends State<ReportDetailPage> {
  List<Map<String, dynamic>> _copies = const [];
  bool _busy = false;
  String get _id => '${widget.report['id']}';
  String get _ref => '${widget.report['reference']}';

  @override
  void initState() {
    super.initState();
    _loadCopies();
  }

  Future<void> _loadCopies() async {
    try {
      final rows = await widget.session.api.get('/api/v1/service-reports/$_id/signed-copies') as List;
      if (mounted) setState(() => _copies = rows.map((e) => Map<String, dynamic>.from(e as Map)).toList());
    } catch (_) {}
  }

  Future<File> _pdfFile() async {
    final bytes = await widget.session.api.getBytes('/api/v1/service-reports/$_id/pdf');
    final dir = await getTemporaryDirectory();
    final file = File('${dir.path}/$_ref.pdf');
    await file.writeAsBytes(bytes, flush: true);
    return file;
  }

  Future<void> _run(Future<void> Function() action) async {
    setState(() => _busy = true);
    try {
      await action();
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _view() => _run(() async {
        final bytes = await widget.session.api.getBytes('/api/v1/service-reports/$_id/pdf');
        await saveAndOpen(bytes, '$_ref.pdf');
      });

  Future<void> _share() => _run(() async {
        final file = await _pdfFile();
        final customer = _details(widget.report)['customer_name'];
        await SharePlus.instance.share(ShareParams(
          files: [XFile(file.path, mimeType: 'application/pdf')],
          subject: 'Service report $_ref',
          text: 'Service report $_ref${customer != null ? ' for $customer' : ''}.',
        ));
      });

  Future<void> _upload(String source) => _run(() async {
        List<int>? bytes;
        var mime = 'image/jpeg';
        if (source == 'pdf') {
          final picked = await FilePicker.platform.pickFiles(type: FileType.custom, allowedExtensions: ['pdf'], withData: true);
          bytes = picked?.files.single.bytes;
          mime = 'application/pdf';
        } else {
          final photo = await ImagePicker().pickImage(
              source: source == 'camera' ? ImageSource.camera : ImageSource.gallery, maxWidth: 2400, maxHeight: 2400, imageQuality: 85);
          bytes = await photo?.readAsBytes();
          if (photo != null && photo.path.toLowerCase().endsWith('.png')) mime = 'image/png';
        }
        if (bytes == null) return;
        final r = await widget.session.api.postBytes('/api/v1/service-reports/$_id/signed-copy', Uint8List.fromList(bytes), mime) as Map;
        if (mounted) showMessage(context, 'Signed copy saved as ${r['file_name']}');
        await _loadCopies();
      });

  void _chooseUpload() => showModalBottomSheet<void>(
        context: context,
        showDragHandle: true,
        builder: (sheet) => SafeArea(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            ListTile(leading: const Icon(Icons.photo_camera_outlined), title: const Text('Take a photo of the signed report'),
                onTap: () { Navigator.pop(sheet); _upload('camera'); }),
            ListTile(leading: const Icon(Icons.photo_library_outlined), title: const Text('Choose from gallery'),
                onTap: () { Navigator.pop(sheet); _upload('gallery'); }),
            ListTile(leading: const Icon(Icons.picture_as_pdf_outlined), title: const Text('Upload a scanned PDF'),
                onTap: () { Navigator.pop(sheet); _upload('pdf'); }),
          ]),
        ),
      );

  Future<void> _openCopy(Map<String, dynamic> copy) => _run(() async {
        final bytes = await widget.session.api.getBytes('/api/v1/service-reports/$_id/signed-copies/${copy['id']}');
        await saveAndOpen(bytes, '${copy['file_name']}', mime: '${copy['mime']}');
      });

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final r = widget.report;
    final d = _details(r);
    final signed = _copies.isNotEmpty;
    Widget step(int n, String title, String text, bool done) => Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          CircleAvatar(
            radius: 12,
            backgroundColor: done ? GwTone.success.bg(context) : c.chip,
            child: done ? Icon(Icons.check, size: 14, color: GwTone.success.fg(context)) : Text('$n', style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700)),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
              Text(text, style: TextStyle(color: c.muted, fontSize: 12.5)),
            ]),
          ),
        ]);
    return Scaffold(
      appBar: AppBar(title: Text(_ref)),
      body: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
        if (_busy) const LinearProgressIndicator(),
        EafsCard(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Expanded(child: Text(d['customer_name'] ?? 'Service report', style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700))),
              GwPill(r['resolution_status'] == 'RESOLVED' ? 'Completed' : 'Pending',
                  tone: r['resolution_status'] == 'RESOLVED' ? GwTone.success : GwTone.warning),
            ]),
            const SizedBox(height: 4),
            Text([fmtDate(r['service_date']), if (d['call_type'] != null) callTypes[d['call_type']] ?? '', if ((d['equipment'] ?? '').isNotEmpty) d['equipment']].join(' · '),
                style: TextStyle(color: c.muted)),
            const SizedBox(height: 12),
            Text('${r['issue']}', maxLines: 3, overflow: TextOverflow.ellipsis),
          ]),
        ),
        const SizedBox(height: 12),
        Row(children: [
          Expanded(child: OutlinedButton.icon(onPressed: _busy ? null : _view, icon: const Icon(Icons.picture_as_pdf_outlined), label: const Text('View PDF'))),
          const SizedBox(width: 10),
          Expanded(child: FilledButton.icon(onPressed: _busy ? null : _share, icon: const Icon(Icons.share_outlined), label: const Text('Share'))),
        ]),
        const SizedBox(height: 20),
        const Text('Customer signature', style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
        const SizedBox(height: 10),
        EafsCard(
          child: Column(children: [
            step(1, 'Print or share the PDF', 'Share it to the customer or a printer.', true),
            const SizedBox(height: 12),
            step(2, 'Customer signs on paper', 'Signature, name, date and company seal.', signed),
            const SizedBox(height: 12),
            step(3, 'Upload the signed copy', 'Photo or scanned PDF. Saved under your name and ID.', signed),
          ]),
        ),
        const SizedBox(height: 12),
        FilledButton.tonalIcon(
          onPressed: _busy ? null : _chooseUpload,
          icon: const Icon(Icons.upload_file),
          label: Text(signed ? 'Upload another page' : 'Upload signed copy'),
        ),
        if (_copies.isNotEmpty) ...[
          const SizedBox(height: 16),
          EafsCard(
            padding: EdgeInsets.zero,
            child: Column(children: [
              for (var i = 0; i < _copies.length; i++) ...[
                if (i > 0) const Divider(height: 1),
                ListTile(
                  leading: GwIconTile(_copies[i]['mime'] == 'application/pdf' ? Icons.picture_as_pdf_outlined : Icons.image_outlined, tone: GwTone.info),
                  title: Text('${_copies[i]['file_name']}', style: const TextStyle(fontSize: 13.5)),
                  subtitle: Text(fmtDate(_copies[i]['uploaded_at'])),
                  onTap: () => _openCopy(_copies[i]),
                ),
              ],
            ]),
          ),
        ],
      ]),
    );
  }
}

class NewReportPage extends StatefulWidget {
  const NewReportPage({super.key, required this.session});
  final EafsSession session;

  @override
  State<NewReportPage> createState() => _NewReportPageState();
}

class _NewReportPageState extends State<NewReportPage> {
  final _f = <String, TextEditingController>{
    for (final k in ['customer_name', 'contact_person', 'customer_phone', 'site_address', 'call_number', 'equipment', 'model',
      'serial_number', 'parts_used', 'customer_remarks', 'issue', 'resolution', 'next_visit'])
      k: TextEditingController(),
  };
  String _callType = 'SERVICE';
  TimeOfDay? _in;
  TimeOfDay? _out;
  String? _status;
  bool _busy = false;
  // One key per form so a retried submit never creates a duplicate report.
  final String _key = const Uuid().v4();

  @override
  void dispose() {
    for (final c in _f.values) {
      c.dispose();
    }
    super.dispose();
  }

  String _t(String k) => _f[k]!.text.trim();
  String _hm(TimeOfDay? t) => t == null ? '' : '${two(t.hour)}:${two(t.minute)}';

  Future<void> _submit() async {
    if (_t('customer_name').isEmpty || _t('issue').isEmpty || _t('resolution').isEmpty || _status == null) {
      showMessage(context, 'Fill in the customer, the problem, the work done and choose a status', error: true);
      return;
    }
    setState(() => _busy = true);
    try {
      final row = await widget.session.api.post('/api/v1/service-reports', {
        'details': {
          for (final k in ['customer_name', 'contact_person', 'customer_phone', 'site_address', 'call_number', 'equipment', 'model', 'serial_number', 'parts_used', 'customer_remarks'])
            k: _t(k),
          'call_type': _callType,
          'time_in': _hm(_in),
          'time_out': _hm(_out),
        },
        'issue': _t('issue'),
        'resolution': _t('resolution'),
        'next_visit': _t('next_visit'),
        'resolution_status': _status,
      }, _key);
      if (!mounted) return;
      showMessage(context, 'Report submitted. Share it and get the customer signature.');
      Navigator.of(context).pop(Map<String, dynamic>.from(row as Map));
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _section(String text) => Padding(
        padding: const EdgeInsets.only(top: 24, bottom: 4),
        child: Text(text.toUpperCase(), style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w700, letterSpacing: .8, color: context.gw.accent)),
      );

  Widget _field(String key, String label, {int lines = 1, int max = 200, TextInputType? type, String? hint}) => Padding(
        padding: const EdgeInsets.only(top: 10),
        child: TextField(
          controller: _f[key],
          minLines: lines,
          maxLines: lines == 1 ? 1 : lines + 3,
          maxLength: max > 300 ? max : null,
          keyboardType: type,
          textCapitalization: TextCapitalization.sentences,
          decoration: InputDecoration(labelText: label, hintText: hint, alignLabelWithHint: lines > 1),
        ),
      );

  Widget _time(String label, TimeOfDay? value, ValueChanged<TimeOfDay> set) => Expanded(
        child: OutlinedButton.icon(
          style: OutlinedButton.styleFrom(minimumSize: const Size(0, 52)),
          onPressed: () async {
            final t = await showTimePicker(context: context, initialTime: value ?? TimeOfDay.now());
            if (t != null) setState(() => set(t));
          },
          icon: const Icon(Icons.schedule, size: 18),
          label: Text(value == null ? label : '$label ${value.format(context)}'),
        ),
      );

  Widget _statusButton(String value, String label, GwTone tone, IconData icon) {
    final selected = _status == value;
    return Expanded(
      child: OutlinedButton.icon(
        style: OutlinedButton.styleFrom(
          minimumSize: const Size(0, 52),
          foregroundColor: tone.fg(context),
          backgroundColor: selected ? tone.bg(context) : context.gw.surface,
          side: BorderSide(color: selected ? tone.fg(context) : context.gw.border, width: selected ? 2 : 1),
        ),
        onPressed: () => setState(() => _status = value),
        icon: Icon(icon, size: 18),
        label: Text(label),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final user = widget.session.user!;
    return Scaffold(
      appBar: AppBar(title: const Text('New service report')),
      body: SafeArea(
        child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 32), children: [
          Container(
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(color: context.gw.accentSoft, borderRadius: BorderRadius.circular(EafsRadius.card)),
            child: Row(children: [
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('SERVICE ENGINEER', style: TextStyle(color: context.gw.accent, fontSize: 11, fontWeight: FontWeight.w700, letterSpacing: 0.6)),
                  const SizedBox(height: 4),
                  Text(user.name, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
                  Text('${user.employeeCode ?? ''} · ${user.branchName}', style: TextStyle(color: context.gw.muted)),
                ]),
              ),
              Icon(Icons.verified_user_outlined, color: context.gw.accent),
            ]),
          ),
          _section('Customer'),
          _field('customer_name', 'Customer / company name *'),
          _field('contact_person', 'Contact person'),
          _field('customer_phone', 'Phone', type: TextInputType.phone),
          _field('site_address', 'Site address', lines: 2, max: 600),
          _section('Call'),
          _field('call_number', 'Call / ticket number (optional)'),
          const SizedBox(height: 12),
          Wrap(spacing: 8, runSpacing: 8, children: [
            for (final e in callTypes.entries)
              ChoiceChip(label: Text(e.value), selected: _callType == e.key, onSelected: (_) => setState(() => _callType = e.key)),
          ]),
          const SizedBox(height: 12),
          Row(children: [
            _time('In', _in, (t) => _in = t),
            const SizedBox(width: 10),
            _time('Out', _out, (t) => _out = t),
          ]),
          _section('Equipment'),
          _field('equipment', 'Equipment / product', hint: 'e.g. Online UPS 10 kVA'),
          Row(children: [
            Expanded(child: _field('model', 'Model')),
            const SizedBox(width: 10),
            Expanded(child: _field('serial_number', 'Serial no.')),
          ]),
          _section('Work'),
          _field('issue', 'Problem reported *', lines: 3, max: 4000),
          _field('resolution', 'Work done / resolution *', lines: 3, max: 8000),
          _field('parts_used', 'Parts / materials used', lines: 2, max: 2000),
          _field('next_visit', 'Recommendation / next visit', lines: 2, max: 2000),
          _field('customer_remarks', 'Customer remarks', lines: 2, max: 1000),
          _section('Status'),
          const SizedBox(height: 8),
          Row(children: [
            _statusButton('RESOLVED', 'Completed', GwTone.success, Icons.check),
            const SizedBox(width: 10),
            _statusButton('NOT_RESOLVED', 'Pending', GwTone.warning, Icons.schedule),
          ]),
          const SizedBox(height: 28),
          FilledButton(onPressed: _busy ? null : _submit, child: Text(_busy ? 'Submitting…' : 'Submit report')),
        ]),
      ),
    );
  }
}
