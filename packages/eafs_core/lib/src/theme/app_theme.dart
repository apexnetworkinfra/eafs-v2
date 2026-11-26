import 'package:flutter/material.dart';

import 'tokens.dart';

/// Material 3 theme shared by the employee and admin apps.
abstract final class EafsTheme {
  static ThemeData light() {
    final scheme = ColorScheme.fromSeed(
      seedColor: EafsColors.primary,
      primary: EafsColors.primary,
      surface: EafsColors.surface,
      error: EafsColors.danger,
    );
    // System font (Roboto on Android, Segoe UI on Windows, SF on iPhone): no runtime download.
    final text = Typography.material2021(platform: TargetPlatform.android).black.apply(
          bodyColor: EafsColors.ink,
          displayColor: EafsColors.ink,
        );

    return ThemeData(
      useMaterial3: true,
      colorScheme: scheme,
      scaffoldBackgroundColor: EafsColors.background,
      textTheme: text,
      appBarTheme: const AppBarTheme(
        backgroundColor: EafsColors.background,
        foregroundColor: EafsColors.ink,
        elevation: 0,
        centerTitle: false,
      ),
      cardTheme: CardThemeData(
        color: EafsColors.surface,
        elevation: 0,
        margin: EdgeInsets.zero,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(EafsRadius.card),
        ),
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          minimumSize: const Size(kEafsMinTouch, 52),
          backgroundColor: EafsColors.primary,
          foregroundColor: Colors.white,
          textStyle: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(EafsRadius.card),
          ),
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          minimumSize: const Size(kEafsMinTouch, 44),
          foregroundColor: EafsColors.ink,
          side: const BorderSide(color: EafsColors.line),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(EafsRadius.input),
          ),
        ),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: EafsColors.surface,
        contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 14),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(EafsRadius.input),
          borderSide: const BorderSide(color: EafsColors.line),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(EafsRadius.input),
          borderSide: const BorderSide(color: EafsColors.line),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(EafsRadius.input),
          borderSide: const BorderSide(color: EafsColors.primary, width: 1.5),
        ),
      ),
      navigationBarTheme: NavigationBarThemeData(
        backgroundColor: EafsColors.surface,
        indicatorColor: EafsColors.primarySoft,
        labelTextStyle: WidgetStateProperty.resolveWith(
          (states) => TextStyle(
            fontSize: 11,
            fontWeight: states.contains(WidgetState.selected)
                ? FontWeight.w600
                : FontWeight.w500,
            color: states.contains(WidgetState.selected)
                ? EafsColors.primary
                : EafsColors.muted,
          ),
        ),
      ),
      dividerColor: EafsColors.line,
    );
  }
}
