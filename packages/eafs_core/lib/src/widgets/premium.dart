import 'package:flutter/material.dart';

import '../theme/tokens.dart';
import 'brand.dart';
import 'common.dart';

/// Premium v2 desktop building blocks, matching the approved phone design:
/// navy hero cards, KPI cards and avatars. Colours come only from the design tokens.

/// One figure on a hero card: "42 at work".
class GwHeroStat {
  const GwHeroStat(this.value, this.label, {this.tone});
  final String value;
  final String label;
  final GwTone? tone; // coloured dot before the label
}

/// Navy hero card: eyebrow, title, a line of stats and actions on the right.
class GwHero extends StatelessWidget {
  const GwHero({super.key, required this.title, this.eyebrow, this.subtitle, this.stats = const [], this.actions = const [], this.leading});
  final String title;
  final String? eyebrow;
  final String? subtitle;
  final List<GwHeroStat> stats;
  final List<Widget> actions;
  final Widget? leading;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(EafsSpace.xxl),
      decoration: BoxDecoration(
        gradient: const LinearGradient(colors: [EafsColors.hero, EafsColors.heroDeep], begin: Alignment.topLeft, end: Alignment.bottomRight),
        borderRadius: BorderRadius.circular(EafsRadius.sheet),
      ),
      child: Stack(children: [
        const Positioned(right: 0, top: 0, child: GwStars(opacity: .18)),
        Wrap(spacing: EafsSpace.xxl, runSpacing: EafsSpace.lg, alignment: WrapAlignment.spaceBetween, crossAxisAlignment: WrapCrossAlignment.center, children: [
          Row(mainAxisSize: MainAxisSize.min, children: [
            if (leading != null) ...[leading!, const SizedBox(width: EafsSpace.lg)],
            Flexible(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
                if (eyebrow != null)
                  Text(eyebrow!.toUpperCase(), style: const TextStyle(color: EafsColors.heroMuted, fontSize: 11.5, fontWeight: FontWeight.w600, letterSpacing: 1.1)),
                if (eyebrow != null) const SizedBox(height: EafsSpace.xs),
                Text(title, style: const TextStyle(color: EafsColors.heroText, fontSize: 24, fontWeight: FontWeight.w800, letterSpacing: -0.4)),
                if (subtitle != null) ...[
                  const SizedBox(height: EafsSpace.xs),
                  Text(subtitle!, style: const TextStyle(color: EafsColors.heroMuted, fontSize: 13.5)),
                ],
                if (stats.isNotEmpty) ...[
                  const SizedBox(height: EafsSpace.md),
                  Wrap(spacing: EafsSpace.xl, runSpacing: EafsSpace.sm, children: [
                    for (final s in stats)
                      Row(mainAxisSize: MainAxisSize.min, children: [
                        if (s.tone != null) ...[
                          Container(width: 8, height: 8, decoration: BoxDecoration(color: s.tone!.onDark, shape: BoxShape.circle)),
                          const SizedBox(width: EafsSpace.sm),
                        ],
                        Text(s.value, style: const TextStyle(color: EafsColors.heroText, fontSize: 17, fontWeight: FontWeight.w800, fontFeatures: [FontFeature.tabularFigures()])),
                        const SizedBox(width: EafsSpace.xs + 2),
                        Text(s.label, style: const TextStyle(color: EafsColors.heroMuted, fontSize: 13)),
                      ]),
                  ]),
                ],
              ]),
            ),
          ]),
          if (actions.isNotEmpty)
            Theme(
              data: Theme.of(context).copyWith(
                outlinedButtonTheme: OutlinedButtonThemeData(
                  style: OutlinedButton.styleFrom(
                      foregroundColor: EafsColors.heroText, side: const BorderSide(color: EafsColors.heroLine), minimumSize: const Size(0, kEafsMinTouch)),
                ),
              ),
              child: Wrap(spacing: EafsSpace.sm, runSpacing: EafsSpace.sm, children: actions),
            ),
        ]),
      ]),
    );
  }
}

/// KPI card: label + icon tile, big number, note (and optional tap).
class GwKpi extends StatelessWidget {
  const GwKpi({super.key, required this.label, required this.value, this.note, required this.icon, this.tone = GwTone.brand, this.onTap});
  final String label;
  final String value;
  final String? note;
  final IconData icon;
  final GwTone tone;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return EafsCard(
      onTap: onTap,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
        Row(children: [
          Expanded(child: Text(label, style: TextStyle(fontSize: 13, fontWeight: FontWeight.w500, color: c.muted))),
          GwIconTile(icon, tone: tone, size: 30),
        ]),
        const SizedBox(height: EafsSpace.md),
        Text(value, style: const TextStyle(fontSize: 28, fontWeight: FontWeight.w800, letterSpacing: -0.6, height: 1, fontFeatures: [FontFeature.tabularFigures()])),
        if (note != null) ...[
          const SizedBox(height: EafsSpace.sm),
          Text(note!, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 12.5, color: c.muted)),
        ],
      ]),
    );
  }
}

/// A responsive row of KPI cards (wraps on narrow screens).
class GwKpiRow extends StatelessWidget {
  const GwKpiRow(this.items, {super.key, this.minWidth = 200});
  final List<Widget> items;
  final double minWidth;

  @override
  Widget build(BuildContext context) => LayoutBuilder(builder: (context, box) {
        final columns = (box.maxWidth / minWidth).floor().clamp(1, items.length);
        final width = (box.maxWidth - (columns - 1) * EafsSpace.lg) / columns;
        return Wrap(spacing: EafsSpace.lg, runSpacing: EafsSpace.lg, children: [for (final i in items) SizedBox(width: width, child: i)]);
      });
}

/// Initials avatar in the accent tint.
class GwAvatar extends StatelessWidget {
  const GwAvatar(this.name, {super.key, this.size = 36});
  final String name;
  final double size;

  @override
  Widget build(BuildContext context) {
    final parts = name.trim().split(RegExp(r'\s+')).where((p) => p.isNotEmpty).toList();
    final initials = parts.isEmpty ? '?' : parts.take(2).map((p) => p[0].toUpperCase()).join();
    return Container(
      width: size,
      height: size,
      alignment: Alignment.center,
      decoration: BoxDecoration(color: context.gw.accentSoft, borderRadius: BorderRadius.circular(size / 2)),
      child: Text(initials, style: TextStyle(color: context.gw.accent, fontWeight: FontWeight.w700, fontSize: size * .36)),
    );
  }
}

/// A table inside a card, scrolling sideways when narrow.
class GwTableCard extends StatelessWidget {
  const GwTableCard({super.key, required this.table, this.title, this.trailing});
  final Widget table;
  final String? title;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) => EafsCard(
        padding: EdgeInsets.zero,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (title != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(EafsSpace.lg, EafsSpace.md, EafsSpace.md, EafsSpace.md),
              child: Row(children: [
                Expanded(child: Text(title!, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700))),
                if (trailing != null) trailing!,
              ]),
            ),
          LayoutBuilder(builder: (context, box) => SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: ConstrainedBox(constraints: BoxConstraints(minWidth: box.maxWidth), child: table),
              )),
        ]),
      );
}
