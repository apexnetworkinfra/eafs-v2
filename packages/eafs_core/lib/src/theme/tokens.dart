import 'package:flutter/material.dart';

/// Grazetech Workforce design tokens (design brief, Nov 2026).
/// Brand: royal blue #0B4F8A, red #E5252E (alerts only), navy #0E1726.
///
/// [EafsColors] holds the light-mode values used by screens that are not
/// theme-aware yet. New code reads [GwColors] through `context.gw`, which
/// switches between light and dark.
abstract final class EafsColors {
  static const primary = Color(0xFF1D4ED8); // royal blue: main buttons, active navigation (Premium v2)
  static const primaryDark = Color(0xFF1E40AF);
  static const primarySoft = Color(0xFFE8F0FE);
  static const primaryTint = Color(0xFFDCE7FB);
  static const red = Color(0xFFE5252E); // alerts, exceptions, critical actions
  static const navy = Color(0xFF0E1726); // dark surfaces, admin side menu
  static const hero = Color(0xFF0B1D3A); // Premium v2 hero cards
  static const heroDeep = Color(0xFF0E2A55); // hero gradient end
  static const heroText = Color(0xFFFFFFFF); // text on hero cards
  static const heroMuted = Color(0xFFA9B8CF); // secondary text on hero cards
  static const heroLine = Color(0x33FFFFFF); // borders / dividers on hero cards

  static const ink = Color(0xFF172033); // main text
  static const body = Color(0xFF344054);
  static const muted = Color(0xFF667085); // secondary text
  static const line = Color(0xFFE5EAF0); // borders
  static const background = Color(0xFFF5F7FA);
  static const surface = Color(0xFFFFFFFF);

  static const success = Color(0xFF16845B); // present, approved, completed
  static const successInk = Color(0xFF12704D);
  static const successSoft = Color(0xFFE6F4EE);
  static const warning = Color(0xFFD99016); // late, pending
  static const warningInk = Color(0xFF9A6408);
  static const warningSoft = Color(0xFFFBF2E1);
  static const danger = Color(0xFFE5252E); // absent, rejected, failed
  static const dangerInk = Color(0xFFB4232A);
  static const dangerSoft = Color(0xFFFCE9EA);
  static const info = Color(0xFF2878C7); // on leave, information
  static const infoInk = Color(0xFF1F6AB0);
  static const infoSoft = Color(0xFFE8F1FA);
  static const exit = Color(0xFFB4232A); // relieving
  static const off = Color(0xFFD3DAE3); // weekly off, holiday
}

/// Theme-aware colours. Read with `context.gw`.
@immutable
class GwColors extends ThemeExtension<GwColors> {
  const GwColors({
    required this.page,
    required this.surface,
    required this.raised,
    required this.border,
    required this.text,
    required this.muted,
    required this.accent,
    required this.accentSoft,
    required this.chip,
    required this.empty,
  });

  final Color page; // screen background
  final Color surface; // cards
  final Color raised; // inputs, segmented controls
  final Color border;
  final Color text;
  final Color muted;
  final Color accent; // royal blue on light, lighter blue on dark (readable)
  final Color accentSoft;
  final Color chip; // neutral chip / avatar background
  final Color empty; // empty dots, tracks

  static const light = GwColors(
    page: Color(0xFFF3F5F9),
    surface: Color(0xFFFFFFFF),
    raised: Color(0xFFEDF1F7),
    border: Color(0xFFE3E8F0),
    text: Color(0xFF0E1726),
    muted: Color(0xFF5B6779),
    accent: Color(0xFF1D4ED8),
    accentSoft: Color(0xFFE8F0FE),
    chip: Color(0xFFEEF2F6),
    empty: Color(0xFFD3DAE3),
  );

  static const dark = GwColors(
    page: Color(0xFF0B1220),
    surface: Color(0xFF131E30),
    raised: Color(0xFF192A40),
    border: Color(0xFF25344B),
    text: Color(0xFFF4F7FB),
    muted: Color(0xFFA7B3C4),
    accent: Color(0xFF7AA7FF),
    accentSoft: Color(0x1F7AA7FF),
    chip: Color(0xFF22344D),
    empty: Color(0xFF2A384E),
  );

  @override
  GwColors copyWith({Color? page, Color? surface, Color? raised, Color? border, Color? text, Color? muted,
      Color? accent, Color? accentSoft, Color? chip, Color? empty}) {
    return GwColors(
      page: page ?? this.page,
      surface: surface ?? this.surface,
      raised: raised ?? this.raised,
      border: border ?? this.border,
      text: text ?? this.text,
      muted: muted ?? this.muted,
      accent: accent ?? this.accent,
      accentSoft: accentSoft ?? this.accentSoft,
      chip: chip ?? this.chip,
      empty: empty ?? this.empty,
    );
  }

  @override
  GwColors lerp(ThemeExtension<GwColors>? other, double t) {
    if (other is! GwColors) return this;
    Color m(Color a, Color b) => Color.lerp(a, b, t)!;
    return GwColors(
      page: m(page, other.page),
      surface: m(surface, other.surface),
      raised: m(raised, other.raised),
      border: m(border, other.border),
      text: m(text, other.text),
      muted: m(muted, other.muted),
      accent: m(accent, other.accent),
      accentSoft: m(accentSoft, other.accentSoft),
      chip: m(chip, other.chip),
      empty: m(empty, other.empty),
    );
  }
}

extension GwContext on BuildContext {
  GwColors get gw => Theme.of(this).extension<GwColors>() ?? GwColors.light;
  bool get isDark => Theme.of(this).brightness == Brightness.dark;
}

/// Tint + ink pairs for each document category in the document vault.
enum DocCategory {
  joining(Color(0xFFE8F1FA), Color(0xFF1F6AB0)),
  employment(Color(0xFFE7EFF8), Color(0xFF0B4F8A)),
  payroll(Color(0xFFE6F4EE), Color(0xFF12704D)),
  service(Color(0xFFEEF2F6), Color(0xFF344054)),
  exit(Color(0xFFFCE9EA), Color(0xFFB4232A));

  const DocCategory(this.tint, this.ink);
  final Color tint;
  final Color ink;
}

/// 8-point spacing scale from the brief.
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
  static const input = 8.0;
  static const button = 8.0;
  static const card = 16.0;
  static const panel = 14.0;
  static const dialog = 16.0;
  static const sheet = 20.0;
  static const chip = 999.0;
}

/// Minimum touch target (dp), per the accessibility rules in the brief.
const double kEafsMinTouch = 48;

/// Inter, bundled in this package (downloaded by CI into fonts/).
const String kEafsFont = 'packages/eafs_core/Inter';
