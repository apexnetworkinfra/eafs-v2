import 'package:flutter/painting.dart';

/// EA&FS design tokens. Values match the screen designs and the v2 spec.
/// Replace [EafsColors.primary] when the client supplies its brand colour.
abstract final class EafsColors {
  static const primary = Color(0xFF0F766E); // teal: main buttons, active tab
  static const primaryDark = Color(0xFF115E59);
  static const primarySoft = Color(0xFFF0FDFA);
  static const primaryTint = Color(0xFFCCFBF1);

  static const ink = Color(0xFF0F172A); // navy: headings, admin side menu
  static const body = Color(0xFF334155);
  static const muted = Color(0xFF64748B);
  static const line = Color(0xFFE2E8F0);
  static const background = Color(0xFFF8FAFC);
  static const surface = Color(0xFFFFFFFF);

  static const success = Color(0xFF16A34A); // present, resolved, paid
  static const successInk = Color(0xFF15803D);
  static const successSoft = Color(0xFFF0FDF4);
  static const warning = Color(0xFFD97706); // late, pending
  static const warningInk = Color(0xFFB45309);
  static const warningSoft = Color(0xFFFFFBEB);
  static const danger = Color(0xFFDC2626); // absent, rejected, not resolved
  static const dangerInk = Color(0xFFB91C1C);
  static const dangerSoft = Color(0xFFFEF2F2);
  static const info = Color(0xFF4F46E5); // transfers
  static const exit = Color(0xFFE11D48); // relieving
  static const off = Color(0xFFCBD5E1); // weekly off, holiday
}

/// Tint + ink pairs for each document category in the document vault.
enum DocCategory {
  joining(Color(0xFFE0F2FE), Color(0xFF0369A1)),
  employment(Color(0xFFCCFBF1), Color(0xFF0F766E)),
  payroll(Color(0xFFDCFCE7), Color(0xFF15803D)),
  service(Color(0xFFEDE9FE), Color(0xFF6D28D9)),
  exit(Color(0xFFFFE4E6), Color(0xFFBE123C));

  const DocCategory(this.tint, this.ink);
  final Color tint;
  final Color ink;
}

abstract final class EafsSpace {
  static const xs = 4.0;
  static const sm = 8.0;
  static const md = 12.0;
  static const lg = 16.0;
  static const xl = 20.0;
  static const xxl = 24.0;
  static const xxxl = 32.0;
}

abstract final class EafsRadius {
  static const input = 12.0;
  static const card = 16.0;
  static const button = 20.0;
  static const chip = 999.0;
}

/// Minimum touch target (dp), per the accessibility rules in the spec.
const double kEafsMinTouch = 48;
