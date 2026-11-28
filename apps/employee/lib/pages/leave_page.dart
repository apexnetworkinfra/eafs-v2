import 'dart:math' as math;

import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

/// Leave: yearly entitlement (12 CL, 6 SL, 12 EL), the next holidays and, from the next
/// update, applying for leave with approval by HR.
class LeavePage extends StatelessWidget {
  const LeavePage({super.key, required this.session});
  final EafsSession session;

  Future<List<Map<String, dynamic>>> _holidays() async {
    final now = DateTime.now();
    final end = DateTime(now.year + 1, now.month, now.day);
    final rows = await session.api.get('/api/v1/shifts/holidays', query: {
      'start': '${now.year}-${two(now.month)}-${two(now.day)}',
      'end': '${end.year}-${two(end.month)}-${two(end.day)}',
    }) as List;
    return rows.map((e) => Map<String, dynamic>.from(e as Map)).where((h) => h['active'] != false).take(4).toList();
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return AsyncView<List<Map<String, dynamic>>>(
      load: _holidays,
      builder: (context, holidays, reload) => RefreshIndicator(
        onRefresh: reload,
        child: ListView(padding: const EdgeInsets.fromLTRB(20, 16, 20, 24), children: [
          const Text('Leave', style: TextStyle(fontSize: 24, fontWeight: FontWeight.w800, letterSpacing: -0.4)),
          Text('Yearly entitlement for ${DateTime.now().year}', style: TextStyle(fontSize: 12.5, color: c.muted)),
          const SizedBox(height: 16),
          const Row(children: [
            Expanded(child: _Balance(label: 'Casual', total: 12, tone: GwTone.brand)),
            SizedBox(width: 10),
            Expanded(child: _Balance(label: 'Sick', total: 6, tone: GwTone.success)),
            SizedBox(width: 10),
            Expanded(child: _Balance(label: 'Earned', total: 12, tone: GwTone.info)),
          ]),
          const SizedBox(height: 14),
          EafsCard(
            child: Row(children: [
              const GwIconTile(Icons.event_note_outlined, size: 44),
              const SizedBox(width: 12),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  const Text('Apply for leave', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
                  Text('Coming in the next update. Until then, ask your HR.', style: TextStyle(fontSize: 12.5, color: c.muted)),
                ]),
              ),
              const GwPill('Soon', tone: GwTone.warning),
            ]),
          ),
          const SizedBox(height: 20),
          Row(children: [
            const Expanded(child: Text('Upcoming holidays', style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700))),
            TextButton(
              onPressed: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => HolidaysPage(api: session.api))),
              child: const Text('All holidays'),
            ),
          ]),
          if (holidays.isEmpty)
            EafsCard(child: Text('No holidays published yet.', style: TextStyle(color: c.muted)))
          else
            EafsCard(
              padding: EdgeInsets.zero,
              child: Column(children: [
                for (var i = 0; i < holidays.length; i++) ...[
                  if (i > 0) Divider(height: 1, color: c.border),
                  HolidayTile(item: holidays[i]),
                ],
              ]),
            ),
        ]),
      ),
    );
  }
}

class _Balance extends StatelessWidget {
  const _Balance({required this.label, required this.total, required this.tone});
  final String label;
  final int total;
  final GwTone tone;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return EafsCard(
      padding: const EdgeInsets.symmetric(vertical: 14, horizontal: 8),
      child: Column(children: [
        SizedBox(
          width: 72,
          height: 72,
          child: CustomPaint(
            painter: _Ring(colour: tone.fg(context), track: tone.bg(context), value: 1),
            child: Center(
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                Text('$total', style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
                Text('days', style: TextStyle(fontSize: 10, color: c.muted, fontWeight: FontWeight.w600)),
              ]),
            ),
          ),
        ),
        const SizedBox(height: 8),
        Text(label, style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700)),
      ]),
    );
  }
}

class _Ring extends CustomPainter {
  _Ring({required this.colour, required this.track, required this.value});
  final Color colour;
  final Color track;
  final double value;

  @override
  void paint(Canvas canvas, Size size) {
    final rect = Offset.zero & size;
    final stroke = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 7
      ..strokeCap = StrokeCap.round;
    canvas.drawArc(rect.deflate(4), 0, math.pi * 2, false, stroke..color = track);
    canvas.drawArc(rect.deflate(4), -math.pi / 2, math.pi * 2 * value, false, stroke..color = colour);
  }

  @override
  bool shouldRepaint(_Ring old) => old.value != value || old.colour != colour;
}
