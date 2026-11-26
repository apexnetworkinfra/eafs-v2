import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Light / Dark / System choice, remembered on the device (design brief §17).
class EafsAppearance extends ChangeNotifier {
  EafsAppearance({ThemeMode initial = ThemeMode.system, FlutterSecureStorage? storage})
      : _mode = initial,
        _storage = storage ?? const FlutterSecureStorage();

  static const _key = 'gw_appearance';
  final FlutterSecureStorage _storage;
  ThemeMode _mode;

  ThemeMode get mode => _mode;

  Future<void> load() async {
    try {
      final saved = await _storage.read(key: _key);
      final match = ThemeMode.values.where((m) => m.name == saved);
      if (match.isNotEmpty && match.first != _mode) {
        _mode = match.first;
        notifyListeners();
      }
    } catch (_) {
      // Keep the default when storage is unavailable.
    }
  }

  Future<void> set(ThemeMode mode) async {
    if (mode == _mode) return;
    _mode = mode;
    notifyListeners();
    try {
      await _storage.write(key: _key, value: mode.name);
    } catch (_) {
      // The choice still applies for this session.
    }
  }
}

/// Light / Dark / System segmented control.
class AppearancePicker extends StatelessWidget {
  const AppearancePicker({super.key, required this.appearance});
  final EafsAppearance appearance;

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: appearance,
      builder: (context, _) => SegmentedButton<ThemeMode>(
        showSelectedIcon: false,
        segments: const [
          ButtonSegment(value: ThemeMode.light, label: Text('Light'), icon: Icon(Icons.light_mode_outlined)),
          ButtonSegment(value: ThemeMode.dark, label: Text('Dark'), icon: Icon(Icons.dark_mode_outlined)),
          ButtonSegment(value: ThemeMode.system, label: Text('System'), icon: Icon(Icons.brightness_auto_outlined)),
        ],
        selected: {appearance.mode},
        onSelectionChanged: (s) => appearance.set(s.first),
      ),
    );
  }
}
