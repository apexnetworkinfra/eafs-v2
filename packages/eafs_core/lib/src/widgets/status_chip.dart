import 'package:flutter/material.dart';

import '../theme/tokens.dart';

/// Attendance, report and salary states. Colour is always paired with a word.
enum EafsStatus {
  onTime('On time', EafsColors.successInk, EafsColors.successSoft),
  late('Late', EafsColors.warningInk, EafsColors.warningSoft),
  absent('Absent', EafsColors.dangerInk, EafsColors.dangerSoft),
  resolved('Resolved', EafsColors.successInk, EafsColors.successSoft),
  notResolved('Not resolved', EafsColors.dangerInk, EafsColors.dangerSoft),
  calculated('Calculated', EafsColors.body, Color(0xFFF1F5F9)),
  approved('Approved', Color(0xFF1D4ED8), Color(0xFFEFF6FF)),
  paid('Paid', EafsColors.successInk, EafsColors.successSoft),
  relieved('Relieved', Color(0xFF7C2D12), Color(0xFFFED7AA));

  const EafsStatus(this.label, this.ink, this.background);
  final String label;
  final Color ink;
  final Color background;
}

class StatusChip extends StatelessWidget {
  const StatusChip(this.status, {super.key, this.label});

  final EafsStatus status;

  /// Optional override, e.g. "Late · 8 min".
  final String? label;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: status.background,
        borderRadius: BorderRadius.circular(EafsRadius.chip),
      ),
      child: Text(
        label ?? status.label,
        style: TextStyle(
          fontSize: 12,
          fontWeight: FontWeight.w600,
          color: status.ink,
        ),
      ),
    );
  }
}
