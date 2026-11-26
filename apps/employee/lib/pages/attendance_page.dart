import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

/// Own attendance history, newest first. Late is judged against the assigned shift.
class AttendancePage extends StatelessWidget {
  const AttendancePage({super.key, required this.session});
  final EafsSession session;

  Future<List<Map<String, dynamic>>> _load() async {
    final rows = await session.api.get('/api/v1/attendance/me/history', query: {'limit': '60'}) as List;
    return rows.map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  @override
  Widget build(BuildContext context) {
    return AsyncView<List<Map<String, dynamic>>>(
      load: _load,
      builder: (context, rows, reload) {
        final late = rows.where((r) => r['late_status'] == 'LATE').length;
        final seconds = rows.fold<double>(0, (sum, r) => sum + ((r['working_duration_seconds'] as num?)?.toDouble() ?? 0));
        return RefreshIndicator(
          onRefresh: reload,
          child: ListView(padding: const EdgeInsets.all(20), children: [
            const Text('Attendance', style: TextStyle(fontSize: 24, fontWeight: FontWeight.w700, letterSpacing: -0.3)),
            const SizedBox(height: 14),
            Row(children: [
              _Summary('${rows.length}', 'Days', GwTone.success.fg(context)),
              const SizedBox(width: 8),
              _Summary('$late', 'Late', GwTone.warning.fg(context)),
              const SizedBox(width: 8),
              _Summary(fmtDuration(Duration(seconds: seconds.round())), 'Worked', context.gw.text),
            ]),
            const SizedBox(height: 16),
            if (rows.isEmpty)
              const EmptyState(icon: Icons.event_available_outlined, title: 'No attendance yet',
                  message: 'Your punches will appear here.')
            else
              for (final r in rows)
                Padding(
                  padding: const EdgeInsets.only(bottom: 10),
                  child: EafsCard(
                    child: Row(children: [
                      Expanded(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text(fmtDate(r['attendance_date'] ?? r['punched_in_at']),
                              style: const TextStyle(fontWeight: FontWeight.w600)),
                          const SizedBox(height: 2),
                          Text('${fmtTime(r['punched_in_at'])} – ${fmtTime(r['punched_out_at'])}'
                              '${r['shift_label'] != null ? ' · ${r['shift_label']}' : ''}',
                              style: TextStyle(color: context.gw.muted, fontSize: 13)),
                        ]),
                      ),
                      if (r['state'] == 'OPEN')
                        const StatusChip(EafsStatus.approved, label: 'On shift')
                      else if (r['late_status'] == 'LATE')
                        const StatusChip(EafsStatus.late)
                      else if (r['late_status'] == 'ON_TIME')
                        const StatusChip(EafsStatus.onTime),
                    ]),
                  ),
                ),
          ]),
        );
      },
    );
  }
}

class _Summary extends StatelessWidget {
  const _Summary(this.value, this.label, this.colour);
  final String value;
  final String label;
  final Color colour;

  @override
  Widget build(BuildContext context) => Expanded(
        child: EafsCard(
          padding: const EdgeInsets.all(12),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(value, style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: colour)),
            Text(label, style: TextStyle(color: context.gw.muted, fontSize: 12)),
          ]),
        ),
      );
}
