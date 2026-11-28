import 'package:flutter/material.dart';

import 'tokens.dart';

/// Material 3 themes (light and dark) shared by the employee and admin apps.
abstract final class EafsTheme {
  static ThemeData light() => _build(Brightness.light, GwColors.light);
  static ThemeData dark() => _build(Brightness.dark, GwColors.dark);

  static ThemeData _build(Brightness brightness, GwColors c) {
    final isDark = brightness == Brightness.dark;
    final scheme = ColorScheme.fromSeed(
      seedColor: EafsColors.primary,
      brightness: brightness,
    ).copyWith(
      primary: isDark ? c.accent : EafsColors.primary,
      onPrimary: isDark ? EafsColors.navy : Colors.white,
      surface: c.surface,
      onSurface: c.text,
      error: EafsColors.danger,
      outline: c.border,
      outlineVariant: c.border,
    );
    final base = isDark ? Typography.material2021().white : Typography.material2021().black;
    final text = base.apply(fontFamily: kEafsFont, bodyColor: c.text, displayColor: c.text);
    final buttonText = const TextStyle(fontFamily: kEafsFont, fontSize: 15, fontWeight: FontWeight.w600);
    final buttonShape = RoundedRectangleBorder(borderRadius: BorderRadius.circular(EafsRadius.button));
    OutlineInputBorder border(Color colour, [double width = 1]) => OutlineInputBorder(
          borderRadius: BorderRadius.circular(EafsRadius.input),
          borderSide: BorderSide(color: colour, width: width),
        );

    return ThemeData(
      useMaterial3: true,
      brightness: brightness,
      colorScheme: scheme,
      fontFamily: kEafsFont,
      scaffoldBackgroundColor: c.page,
      textTheme: text,
      extensions: [c],
      appBarTheme: AppBarTheme(
        backgroundColor: c.surface,
        foregroundColor: c.text,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        scrolledUnderElevation: 0,
        centerTitle: false,
        shape: Border(bottom: BorderSide(color: c.border)),
        titleTextStyle: TextStyle(fontFamily: kEafsFont, fontSize: 18, fontWeight: FontWeight.w700, color: c.text),
      ),
      cardTheme: CardThemeData(
        color: c.surface,
        elevation: 0,
        margin: EdgeInsets.zero,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(EafsRadius.card),
          side: BorderSide(color: c.border),
        ),
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          minimumSize: const Size(kEafsMinTouch, 48),
          backgroundColor: EafsColors.primary,
          foregroundColor: Colors.white,
          disabledBackgroundColor: c.raised,
          textStyle: buttonText,
          shape: buttonShape,
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          minimumSize: const Size(kEafsMinTouch, 44),
          foregroundColor: c.text,
          side: BorderSide(color: c.border),
          textStyle: buttonText,
          shape: buttonShape,
        ),
      ),
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(foregroundColor: c.accent, textStyle: buttonText, shape: buttonShape),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: c.surface,
        contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 14),
        hintStyle: TextStyle(color: c.muted),
        border: border(c.border),
        enabledBorder: border(c.border),
        focusedBorder: border(c.accent, 1.5),
        errorBorder: border(EafsColors.danger),
      ),
      segmentedButtonTheme: SegmentedButtonThemeData(
        style: SegmentedButton.styleFrom(
          selectedBackgroundColor: c.accentSoft,
          selectedForegroundColor: c.accent,
          foregroundColor: c.muted,
          side: BorderSide(color: c.border),
          shape: buttonShape,
        ),
      ),
      navigationBarTheme: NavigationBarThemeData(
        backgroundColor: c.surface,
        surfaceTintColor: Colors.transparent,
        indicatorColor: c.accentSoft,
        height: 68,
        iconTheme: WidgetStateProperty.resolveWith(
          (s) => IconThemeData(size: 23, color: s.contains(WidgetState.selected) ? c.accent : c.muted),
        ),
        labelTextStyle: WidgetStateProperty.resolveWith(
          (s) => TextStyle(
            fontFamily: kEafsFont,
            fontSize: 11,
            fontWeight: s.contains(WidgetState.selected) ? FontWeight.w600 : FontWeight.w500,
            color: s.contains(WidgetState.selected) ? c.accent : c.muted,
          ),
        ),
      ),
      dialogTheme: DialogThemeData(
        backgroundColor: c.surface,
        surfaceTintColor: Colors.transparent,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(EafsRadius.dialog)),
      ),
      bottomSheetTheme: BottomSheetThemeData(
        backgroundColor: c.surface,
        surfaceTintColor: Colors.transparent,
        shape: const RoundedRectangleBorder(
            borderRadius: BorderRadius.vertical(top: Radius.circular(EafsRadius.sheet))),
      ),
      snackBarTheme: const SnackBarThemeData(behavior: SnackBarBehavior.floating),
      dividerTheme: DividerThemeData(color: c.border, space: 1, thickness: 1),
      // Premium v2 tables: tinted header, roomy rows, hairline dividers.
      dataTableTheme: DataTableThemeData(
        headingRowColor: WidgetStatePropertyAll(c.raised),
        headingTextStyle: TextStyle(fontWeight: FontWeight.w600, fontSize: 12.5, color: c.muted, letterSpacing: 0.2),
        dataTextStyle: TextStyle(fontSize: 13.5, color: c.text),
        dataRowMinHeight: 56,
        dataRowMaxHeight: 64,
        headingRowHeight: 44,
        horizontalMargin: EafsSpace.lg,
        columnSpacing: EafsSpace.xxl,
        dividerThickness: 1,
      ),
      dividerColor: c.border,
      listTileTheme: ListTileThemeData(iconColor: c.muted, textColor: c.text),
      progressIndicatorTheme: ProgressIndicatorThemeData(color: c.accent),
    );
  }
}
