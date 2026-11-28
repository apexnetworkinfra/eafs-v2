import 'dart:async';

import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

String _iso(DateTime d) => '${d.year}-${two(d.month)}-${two(d.day)}';

/// Day status words and tones (locked rule: no fixed hours; 8 h full day, 4.5 h half day).
const liveStatuses = <String, (String, GwTone)>{
  'WORKING': ('Working', GwTone.brand),
  'PRESENT': ('Present', GwTone.success),
  'HALF_DAY': ('Half day', GwTone.warning),
  'SHORT_DAY': ('Short day', GwTone.danger),
  'ABSENT': ('Absent', GwTone.danger),
  'ON_LEAVE': ('On leave', GwTone.info),
  'NOT_PUNCHED_IN': ('Not punched in', GwTone.neutral),
  'INCOMPLETE': ('Incomplete', GwTone.danger),
  'OFF': ('Off', GwTone.neutral),
  'HOLIDAY': ('Holiday', GwTone.success),
  'OFF_DAY_WORK': ('Off-day work', GwTone.info),
};

/// Live Attendance (Milestone 2): today's attendance by employee with hours, status and location.
/// No edit action by design: changes go through corrections.
class LiveAttendancePage extends StatefulWidget {
  const LiveAttendancePage({super.key, required this.session});
  final EafsSession session;

  @override
  State<LiveAttendancePage> createState() => _LiveAttendancePageState();
}

class _LiveAttendancePageState extends State<LiveAttendancePage> {
  DateTime _day = DateTime.now();
  String _status = '';
  String _q = '';
  Map<String, dynamic>? _data;
  Object? _error;
  bool _loading = true;
  Timer? _auto;
  Timer? _debounce;

  bool get _isToday => _iso(_day) == _iso(DateTime.now());

  @override
  void initState() {
    super.initState();
    _load();
    _auto = Timer.periodic(const Duration(seconds: 60), (_) {
      if (_isToday && mounted) _load(quiet: true);
    });
  }

  @override
  void dispose() {
    _auto?.cancel();
    _debounce?.cancel();
    super.dispose();
  }

  Future<void> _load({bool quiet = false}) async {
    if (!quiet) setState(() => _loading = true);
    try {
      final data = await widget.session.api.get('/api/v1/attendance-management/daily', query: {
        'day': _iso(_day),
        'limit': '100',
        if (_status.isNotEmpty) 'status': _status,
        if (_q.trim().isNotEmpty) 'q': _q.trim(),
      });
      if (mounted) {
        setState(() {
          _data = Map<String, dynamic>.from(data as Map);
          _error = null;
          _loading = false;
        });
      }
    } on EafsApiException catch (e) {
      if (e.statusCode == 401) return widget.session.expired();
      if (mounted) {
        setState(() {
          _error = e;
          _loading = false;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = e;
          _loading = false;
        });
      }
    }
  }

  Future<void> _pickDay() async {
    final picked = await showDatePicker(
      context: context,
      initialDate: _day,
      firstDate: DateTime(2025),
      lastDate: DateTime.now(),
    );
    if (picked != null) {
      _day = picked;
      _load();
    }
  }

  Future<void> _export() async {
    try {
      final bytes = await widget.session.api.getBytes('/api/v1/attendance-management/export',
          query: {'start': _iso(_day), 'end': _iso(_day), 'format': 'xlsx'});
      await saveAndOpen(bytes, 'attendance-${_iso(_day)}.xlsx',
          mime: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
    } catch (e) {
      if (mounted) showMessage(context, 'Unable to export attendance. Please try again.', error: true);
    }
  }

  void _search(String v) {
    _q = v;
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 400), _load);
  }

  Future<void> _open(Map<String, dynamic> r) async {
    final changed = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => _Detail(session: widget.session, row: r),
    );
    if (changed == true) _load(quiet: true);
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final live = Map<String, dynamic>.from((_data?['summary'] as Map?)?['live'] as Map? ?? {});
    final total = ((_data?['summary'] as Map?)?['total_employees'] as num?)?.toInt() ?? 0;
    final rows = List<Map<String, dynamic>>.from(
        ((_data?['records'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)));
    int n(String k) => (live[k] as num?)?.toInt() ?? 0;
    final cards = <(String, String, int, Color)>[
      ('', 'All', total, c.muted),
      ('WORKING', 'Working now', n('WORKING'), GwTone.brand.fg(context)),
      ('PRESENT', 'Present', n('PRESENT'), GwTone.success.fg(context)),
      ('HALF_DAY', 'Half day', n('HALF_DAY'), GwTone.warning.fg(context)),
      ('ABSENT', 'Absent', n('ABSENT'), GwTone.danger.fg(context)),
      ('ON_LEAVE', 'On leave', n('ON_LEAVE'), GwTone.info.fg(context)),
      ('NOT_PUNCHED_IN', 'Not punched in', n('NOT_PUNCHED_IN'), c.muted),
      ('OUT_OF_RANGE', 'Out of range', n('OUT_OF_RANGE'), GwTone.warning.fg(context)),
    ];

    return LayoutBuilder(builder: (context, box) {
      final wide = box.maxWidth >= 900;
      final pad = box.maxWidth < 600 ? 16.0 : 24.0;
      return RefreshIndicator(
        onRefresh: _load,
        child: ListView(padding: EdgeInsets.all(pad), children: [
          GwHero(
            eyebrow: 'Live Attendance',
            title: '${_isToday ? 'Today, ' : ''}${fmtDay(_day)}',
            subtitle: 'Full day 8 h · half day 4.5 h',
            stats: [
              GwHeroStat('${n('PRESENT') + n('WORKING')}', 'at work', tone: GwTone.success),
              GwHeroStat('${n('ABSENT')}', 'absent', tone: GwTone.danger),
              GwHeroStat('${n('ON_LEAVE')}', 'on leave', tone: GwTone.info),
              GwHeroStat('${rows.where(needsFaceReview).length}', 'face checks to review', tone: GwTone.warning),
            ],
            actions: [
              OutlinedButton.icon(onPressed: _pickDay, icon: const Icon(Icons.calendar_today_outlined, size: 18), label: Text(fmtDate(_iso(_day)))),
              OutlinedButton.icon(onPressed: _load, icon: const Icon(Icons.refresh, size: 18), label: const Text('Refresh')),
              FilledButton.icon(onPressed: _export, icon: const Icon(Icons.download_outlined, size: 18), label: const Text('Export Excel')),
            ],
          ),
          const SizedBox(height: 16),
          if (box.maxWidth < 600)
            SizedBox(
              height: 38,
              child: ListView(scrollDirection: Axis.horizontal, children: [
                for (final card in cards)
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: Material(
                      color: _status == card.$1 ? EafsColors.hero : c.surface,
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12), side: BorderSide(color: _status == card.$1 ? EafsColors.hero : c.border)),
                      child: InkWell(
                        borderRadius: BorderRadius.circular(12),
                        onTap: () {
                          setState(() => _status = card.$1);
                          _load();
                        },
                        child: Padding(
                          padding: const EdgeInsets.symmetric(horizontal: 12),
                          child: Row(children: [
                            Text(card.$2, style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700, color: _status == card.$1 ? Colors.white : c.text)),
                            const SizedBox(width: 6),
                            Text('${card.$3}', style: TextStyle(fontSize: 12, fontWeight: FontWeight.w800, color: _status == card.$1 ? Colors.white70 : card.$4)),
                          ]),
                        ),
                      ),
                    ),
                  ),
              ]),
            )
          else
          Wrap(spacing: 10, runSpacing: 10, children: [
            for (final card in cards)
              _CountCard(
                label: card.$2,
                value: card.$3,
                colour: card.$4,
                selected: _status == card.$1,
                width: wide ? 150 : (box.maxWidth - pad * 2 - 10) / 2,
                onTap: () {
                  setState(() => _status = card.$1);
                  _load();
                },
              ),
          ]),
          const SizedBox(height: 16),
          TextField(
            onChanged: _search,
            decoration: const InputDecoration(prefixIcon: Icon(Icons.search), hintText: 'Search name or employee ID'),
          ),
          const SizedBox(height: 12),
          if (_loading && _data == null)
            const Padding(padding: EdgeInsets.all(40), child: Center(child: CircularProgressIndicator()))
          else if (_error != null)
            EafsCard(
              child: Text('Unable to load attendance. Please check your connection and try again.',
                  style: TextStyle(color: GwTone.danger.fg(context))),
            )
          else if (rows.isEmpty)
            EmptyState(
              icon: Icons.event_busy_outlined,
              title: _q.isNotEmpty ? 'No employees match your search.' : 'No attendance records found for the selected date.',
            )
          else if (wide)
            _Table(rows: rows, onOpen: _open)
          else
            Column(children: [for (final r in rows) Padding(padding: const EdgeInsets.only(bottom: 10), child: _Card(row: r, onOpen: _open))]),
          if (_data?['has_more'] == true)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: Text('Showing the first 100 of ${_data?['total']}. Use search or the cards to narrow the list.',
                  style: TextStyle(color: c.muted, fontSize: 12.5)),
            ),
        ]),
      );
    });
  }
}

String _hours(Map<String, dynamic> r) {
  final s = (r['worked_seconds'] as num?)?.toInt();
  if (s == null) return '—';
  return fmtDuration(Duration(seconds: s));
}

String _location(Map<String, dynamic> r) {
  if (r['punched_in_at'] == null) return '—';
  if (r['location_exempt'] == true || (r['in_lat'] == null && r['location_rule'] == 'OFF')) return 'Location off';
  final d = (r['distance_m'] as num?)?.toInt();
  final place = '${r['in_place'] ?? ''}'.trim();
  final dist = d == null ? '' : (d >= 1000 ? '${(d / 1000).toStringAsFixed(1)} km' : '$d m');
  if (r['location_rule'] == 'FIELD') return place.isNotEmpty ? place : 'Field · location logged';
  if (r['out_of_range'] == true) return 'Out of range · ${place.isNotEmpty ? place : dist}';
  if (place.isNotEmpty) return place;
  return dist.isEmpty ? 'Location logged' : 'At office · $dist';
}

/// Face check on punch-in (review flag only; it never blocks a punch).
GwPill? facePill(Map<String, dynamic> r) {
  final f = r['face'];
  if (f is! Map) return null;
  if (f['reviewed_at'] != null) return const GwPill('Face reviewed', tone: GwTone.neutral);
  return switch ('${f['result']}') {
    'MATCH' => const GwPill('Face OK', tone: GwTone.success),
    'NO_FACE' => const GwPill('No face — review', tone: GwTone.warning),
    _ => const GwPill('Face mismatch — review', tone: GwTone.danger),
  };
}

bool needsFaceReview(Map<String, dynamic> r) => r['face'] is Map && r['face']['result'] != 'MATCH' && r['face']['reviewed_at'] == null;

Widget _pill(Map<String, dynamic> r) {
  final s = liveStatuses['${r['day_status']}'] ?? ('${r['day_status'] ?? '—'}', GwTone.neutral);
  final face = facePill(r);
  return Wrap(spacing: 4, runSpacing: 4, children: [
    GwPill(s.$1, tone: s.$2),
    if (r['offline_review'] == true) const GwPill('Review', tone: GwTone.warning),
    if (face != null) face,
  ]);
}

class _CountCard extends StatelessWidget {
  const _CountCard({required this.label, required this.value, required this.colour, required this.selected,
    required this.width, required this.onTap});
  final String label;
  final int value;
  final Color colour;
  final bool selected;
  final double width;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return SizedBox(
      width: width,
      child: Material(
        color: c.surface,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(EafsRadius.card),
          side: BorderSide(color: selected ? c.accent : c.border, width: selected ? 1.5 : 1),
        ),
        child: InkWell(
          borderRadius: BorderRadius.circular(EafsRadius.card),
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Container(width: 8, height: 8, decoration: BoxDecoration(color: colour, shape: BoxShape.circle)),
                const SizedBox(width: 6),
                Expanded(child: Text(label, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 12.5, color: c.muted))),
              ]),
              const SizedBox(height: 6),
              Text('$value', style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w700)),
            ]),
          ),
        ),
      ),
    );
  }
}

class _Table extends StatelessWidget {
  const _Table({required this.rows, required this.onOpen});
  final List<Map<String, dynamic>> rows;
  final void Function(Map<String, dynamic>) onOpen;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    const flex = [5, 3, 2, 2, 2, 3, 4];
    Widget cell(int i, Widget child) => Expanded(flex: flex[i], child: child);
    final head = TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600, letterSpacing: .6, color: c.muted);
    return EafsCard(
      padding: EdgeInsets.zero,
      child: Column(children: [
        Container(
          color: c.raised.withValues(alpha: .5),
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
          child: Row(children: [
            for (final (i, h) in ['EMPLOYEE', 'BRANCH', 'IN', 'OUT', 'HOURS', 'STATUS', 'LOCATION'].indexed)
              cell(i, Text(h, style: head)),
          ]),
        ),
        for (final r in rows)
          InkWell(
            onTap: () => onOpen(r),
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
              decoration: BoxDecoration(border: Border(top: BorderSide(color: c.border))),
              child: Row(children: [
                cell(0, Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('${r['employee_name']}', style: const TextStyle(fontWeight: FontWeight.w600)),
                  Text('${r['employee_code'] ?? ''}', style: TextStyle(fontSize: 12, color: c.muted)),
                ])),
                cell(1, Text('${r['branch_name'] ?? ''}')),
                cell(2, Text(fmtTime(r['punched_in_at']), style: const TextStyle(fontWeight: FontWeight.w600))),
                cell(3, Text(fmtTime(r['punched_out_at']))),
                cell(4, Text(_hours(r))),
                cell(5, Align(alignment: Alignment.centerLeft, child: _pill(r))),
                cell(6, Text(_location(r),
                    style: TextStyle(fontSize: 12.5, color: r['out_of_range'] == true ? GwTone.warning.fg(context) : c.muted))),
              ]),
            ),
          ),
      ]),
    );
  }
}

class _Card extends StatelessWidget {
  const _Card({required this.row, required this.onOpen});
  final Map<String, dynamic> row;
  final void Function(Map<String, dynamic>) onOpen;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final r = row;
    final name = '${r['employee_name'] ?? ''}';
    final initials = name.trim().split(RegExp(r'\s+')).where((p) => p.isNotEmpty).take(2).map((p) => p[0].toUpperCase()).join();
    final times = r['punched_in_at'] == null
        ? 'No punch yet'
        : r['punched_out_at'] == null
            ? 'In ${fmtTime(r['punched_in_at'])} · ${_hours(r)}'
            : '${fmtTime(r['punched_in_at'])} – ${fmtTime(r['punched_out_at'])} · ${_hours(r)}';
    final where = _location(r);
    return EafsCard(
      onTap: () => onOpen(r),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 11),
      child: Row(children: [
        CircleAvatar(radius: 20, backgroundColor: c.accentSoft, child: Text(initials, style: TextStyle(color: c.accent, fontSize: 13, fontWeight: FontWeight.w800))),
        const SizedBox(width: 11),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Flexible(child: Text(name, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5))),
              const SizedBox(width: 6),
              Text('${r['employee_code'] ?? ''}', style: TextStyle(fontSize: 11, color: c.muted, fontWeight: FontWeight.w600)),
            ]),
            Text(where == '—' ? times : '$times · $where', maxLines: 1, overflow: TextOverflow.ellipsis,
                style: TextStyle(fontSize: 12, color: r['out_of_range'] == true ? GwTone.warning.fg(context) : c.muted)),
          ]),
        ),
        const SizedBox(width: 8),
        _pill(r),
      ]),
    );
  }
}

class _Detail extends StatelessWidget {
  const _Detail({required this.session, required this.row});
  final EafsSession session;
  final Map<String, dynamic> row;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final r = row;
    final id = r['attendance_id'];
    return SafeArea(
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(20, 0, 20, 24),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('${r['employee_name']}', style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
                Text('${r['employee_code'] ?? ''} · ${r['branch_name'] ?? ''}', style: TextStyle(color: c.muted)),
              ]),
            ),
            _pill(r),
          ]),
          const SizedBox(height: 16),
          if (id != null)
            ClipRRect(
              borderRadius: BorderRadius.circular(EafsRadius.card),
              child: SizedBox(
                height: 260,
                child: FutureBuilder(
                  future: session.api.getBytes('/api/v1/attendance/$id/selfie'),
                  builder: (context, snap) {
                    if (snap.hasData) return Image.memory(snap.data!, fit: BoxFit.cover, semanticLabel: 'Punch-in selfie');
                    if (snap.hasError) {
                      return Container(
                          color: c.raised,
                          alignment: Alignment.center,
                          child: Text('Selfie unavailable', style: TextStyle(color: c.muted)));
                    }
                    return Container(color: c.raised, alignment: Alignment.center, child: const CircularProgressIndicator());
                  },
                ),
              ),
            ),
          const SizedBox(height: 12),
          InfoRow('Punch in', fmtTime(r['punched_in_at'])),
          InfoRow('Punch out', fmtTime(r['punched_out_at'])),
          InfoRow('Hours worked', _hours(r)),
          InfoRow('Location', _location(r)),
          if ('${r['out_place'] ?? ''}'.isNotEmpty) InfoRow('Punch-out place', '${r['out_place']}'),
          InfoRow('Location rule', {'OFFICE': 'Office', 'FIELD': 'Field', 'OFF': 'Off'}['${r['location_rule']}'] ?? 'Office'),
          if (r['distance_m'] != null) InfoRow('Distance from office', '${r['distance_m']} m'),
          if (r['offline'] == true)
            InfoRow('Offline punch', r['offline_review'] == true
                ? 'Saved on the phone and sent more than 24 hours later. Please review.'
                : 'Saved on the phone without internet and sent later. Punch time is the phone time.'),
          if (r['in_lat'] != null) InfoRow('Coordinates', '${r['in_lat']}, ${r['in_lon']}'),
          if (r['corrected'] == true || r['correction'] != null) InfoRow('Correction', 'Approved correction applied'),
          if (r['face'] is Map) ...[
            InfoRow('Face check', switch ('${r['face']['result']}') {
              'MATCH' => 'Face OK (score ${(toNum(r['face']['score']) * 100).round()})',
              'NO_FACE' => 'No face found in the selfie',
              _ => 'Face mismatch (score ${(toNum(r['face']['score']) * 100).round()})',
            }),
            if (r['face']['reviewed_at'] != null)
              InfoRow('Reviewed', '${fmtDate(r['face']['reviewed_at'])}${'${r['face']['review_note'] ?? ''}'.isEmpty ? '' : ' · ${r['face']['review_note']}'}')
            else if (needsFaceReview(r))
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: FilledButton.tonalIcon(
                  style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(kEafsMinTouch)),
                  onPressed: () async {
                    final note = await askNote(context, title: 'Mark face check reviewed?', action: 'Mark reviewed', hint: 'What did you check? (optional)');
                    if (note == null) return;
                    try {
                      await session.api.post('/api/v1/face/checks/$id/review', {'note': note});
                      if (context.mounted) {
                        Navigator.of(context).pop(true);
                        showMessage(context, 'Face check marked reviewed');
                      }
                    } catch (e) {
                      if (context.mounted) showMessage(context, e, error: true);
                    }
                  },
                  icon: const Icon(Icons.verified_user_outlined),
                  label: const Text('Mark reviewed'),
                ),
              ),
          ],
          const SizedBox(height: 12),
          if (r['in_lat'] != null)
            OutlinedButton.icon(
              onPressed: () => launchUrl(
                  Uri.parse('https://www.google.com/maps/search/?api=1&query=${r['in_lat']},${r['in_lon']}'),
                  mode: LaunchMode.externalApplication),
              icon: const Icon(Icons.map_outlined),
              label: const Text('Open in Maps'),
            ),
          const SizedBox(height: 8),
          Text('Attendance cannot be edited here. Changes go through a correction request, with a full history.',
              style: TextStyle(fontSize: 12.5, color: c.muted)),
        ]),
      ),
    );
  }
}
