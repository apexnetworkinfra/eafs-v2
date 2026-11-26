import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../theme/tokens.dart';

/// The Grazetech tree logo (blue tree, red stars) on a white tile, as in the designs.
/// The logo itself is never recoloured.
class GwLogo extends StatelessWidget {
  const GwLogo({super.key, this.size = 40, this.tile = true});
  final double size;
  final bool tile;

  @override
  Widget build(BuildContext context) {
    final image = Image.asset(
      'assets/grazetech-mark.png',
      package: 'eafs_core',
      width: size * .8,
      height: size * .66,
      fit: BoxFit.contain,
      semanticLabel: 'Grazetech logo',
    );
    if (!tile) return image;
    return Container(
      width: size,
      height: size,
      alignment: Alignment.center,
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(size * .27),
        border: Border.all(color: const Color(0x14000000)),
      ),
      child: image,
    );
  }
}

/// "GRAZETECH / WORKFORCE" lock-up used next to the logo.
class GwWordmark extends StatelessWidget {
  const GwWordmark({super.key, this.onDark = false, this.subtitle = 'WORKFORCE'});
  final bool onDark;
  final String subtitle;

  @override
  Widget build(BuildContext context) {
    final main = onDark ? Colors.white : context.gw.text;
    final sub = onDark ? const Color(0xFF93A1B5) : context.gw.muted;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
      Text('GRAZETECH',
          style: TextStyle(color: main, fontWeight: FontWeight.w700, fontSize: 14, letterSpacing: 0.9)),
      Text(subtitle,
          style: TextStyle(color: sub, fontWeight: FontWeight.w600, fontSize: 10.5, letterSpacing: 1.1)),
    ]);
  }
}

/// A few faint red stars, echoing the logo. Decoration only.
class GwStars extends StatelessWidget {
  const GwStars({super.key, this.opacity = .3, this.width = 140, this.height = 80});
  final double opacity;
  final double width;
  final double height;

  @override
  Widget build(BuildContext context) => ExcludeSemantics(
        child: CustomPaint(size: Size(width, height), painter: _StarsPainter(opacity)),
      );
}

class _StarsPainter extends CustomPainter {
  _StarsPainter(this.opacity);
  final double opacity;

  static const _stars = [
    [0.15, 0.20, 0.07],
    [0.55, 0.45, 0.05],
    [0.85, 0.12, 0.05],
    [0.35, 0.75, 0.04],
    [0.80, 0.78, 0.045],
  ];

  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()..color = EafsColors.red.withValues(alpha: opacity);
    for (final s in _stars) {
      final c = Offset(s[0] * size.width, s[1] * size.height);
      final r = s[2] * size.width;
      final path = Path();
      for (var i = 0; i < 10; i++) {
        final radius = i.isEven ? r : r * .45;
        final angle = -math.pi / 2 + i * math.pi / 5;
        final p = c + Offset(math.cos(angle) * radius, math.sin(angle) * radius);
        i == 0 ? path.moveTo(p.dx, p.dy) : path.lineTo(p.dx, p.dy);
      }
      canvas.drawPath(path..close(), paint);
    }
  }

  @override
  bool shouldRepaint(_StarsPainter old) => old.opacity != opacity;
}

/// Tones for pills and icon tiles. Colour always comes with a word.
enum GwTone {
  success(EafsColors.successInk, EafsColors.successSoft, Color(0xFF3FBF8A)),
  warning(EafsColors.warningInk, EafsColors.warningSoft, Color(0xFFE8A93A)),
  danger(EafsColors.dangerInk, EafsColors.dangerSoft, Color(0xFFF0646A)),
  info(EafsColors.infoInk, EafsColors.infoSoft, Color(0xFF5EA2E3)),
  brand(EafsColors.primary, EafsColors.primarySoft, Color(0xFF6FA8E8)),
  neutral(EafsColors.body, Color(0xFFEEF2F6), Color(0xFFC9D3E1));

  const GwTone(this.ink, this.soft, this.onDark);
  final Color ink;
  final Color soft;
  final Color onDark; // readable ink on dark surfaces

  Color fg(BuildContext context) => context.isDark ? onDark : ink;
  Color bg(BuildContext context) => context.isDark ? onDark.withValues(alpha: .14) : soft;
}

class GwPill extends StatelessWidget {
  const GwPill(this.label, {super.key, this.tone = GwTone.neutral, this.dot = false});
  final String label;
  final GwTone tone;
  final bool dot;

  @override
  Widget build(BuildContext context) {
    final fg = tone.fg(context);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(color: tone.bg(context), borderRadius: BorderRadius.circular(EafsRadius.chip)),
      child: Row(mainAxisSize: MainAxisSize.min, children: [
        if (dot) ...[
          Container(width: 6, height: 6, decoration: BoxDecoration(color: fg, shape: BoxShape.circle)),
          const SizedBox(width: 6),
        ],
        Text(label, style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: fg)),
      ]),
    );
  }
}

/// Small rounded square holding an outline icon, tinted by tone.
class GwIconTile extends StatelessWidget {
  const GwIconTile(this.icon, {super.key, this.tone = GwTone.brand, this.size = 32});
  final IconData icon;
  final GwTone tone;
  final double size;

  @override
  Widget build(BuildContext context) => Container(
        width: size,
        height: size,
        decoration: BoxDecoration(color: tone.bg(context), borderRadius: BorderRadius.circular(8)),
        child: Icon(icon, size: size * .52, color: tone.fg(context)),
      );
}

/// Page heading with optional description and actions, as in the admin designs.
class GwPageHeader extends StatelessWidget {
  const GwPageHeader({super.key, required this.title, this.subtitle, this.actions = const []});
  final String title;
  final String? subtitle;
  final List<Widget> actions;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return Wrap(
      spacing: 16,
      runSpacing: 12,
      alignment: WrapAlignment.spaceBetween,
      crossAxisAlignment: WrapCrossAlignment.end,
      children: [
        Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
          Text(title, style: const TextStyle(fontSize: 26, fontWeight: FontWeight.w700, letterSpacing: -0.4)),
          if (subtitle != null) ...[
            const SizedBox(height: 4),
            Text(subtitle!, style: TextStyle(fontSize: 14, color: c.muted)),
          ],
        ]),
        if (actions.isNotEmpty) Wrap(spacing: 8, runSpacing: 8, children: actions),
      ],
    );
  }
}

/// Section card with a title row (and optional trailing action).
class GwSection extends StatelessWidget {
  const GwSection({super.key, required this.title, this.subtitle, this.trailing, required this.child,
    this.padding = const EdgeInsets.all(20)});
  final String title;
  final String? subtitle;
  final Widget? trailing;
  final Widget child;
  final EdgeInsetsGeometry padding;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return Container(
      padding: padding,
      decoration: BoxDecoration(
        color: c.surface,
        borderRadius: BorderRadius.circular(EafsRadius.panel),
        border: Border.all(color: c.border),
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
        Row(children: [
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(title, style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w600)),
              if (subtitle != null) Text(subtitle!, style: TextStyle(fontSize: 13, color: c.muted)),
            ]),
          ),
          if (trailing != null) trailing!,
        ]),
        const SizedBox(height: 14),
        child,
      ]),
    );
  }
}
