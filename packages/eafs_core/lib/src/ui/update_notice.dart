import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:url_launcher/url_launcher.dart';

import '../widgets/brand.dart';

/// Build number baked in by CI (--dart-define=GW_BUILD=<run number>); 0 for local builds.
const int kGwBuild = int.fromEnvironment('GW_BUILD');

const _site = 'https://attendance.grazetech.in';

/// Shows "New version available" when the server has a newer build:
/// - website: compares with /version.json and offers Refresh;
/// - Android apps: compares with /download/<apk>.json and opens the APK download (Android then asks Install).
/// Checks on start and then every 5 minutes (web) or 30 minutes (apps). Never blocks the app.
class UpdateNotice extends StatefulWidget {
  const UpdateNotice({super.key, required this.child, this.apkName});

  /// e.g. 'grazetech-workforce.apk' (employee) or 'grazetech-workforce-admin.apk' (admin); null on web.
  final String? apkName;
  final Widget child;

  @override
  State<UpdateNotice> createState() => _UpdateNoticeState();
}

class _UpdateNoticeState extends State<UpdateNotice> {
  Timer? _timer;
  int? _available;
  bool _dismissed = false;

  @override
  void initState() {
    super.initState();
    if (kGwBuild == 0) return; // local/dev build: nothing to compare with
    if (!kIsWeb && widget.apkName == null) return;
    _check();
    _timer = Timer.periodic(Duration(minutes: kIsWeb ? 5 : 30), (_) => _check());
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Uri get _versionUri {
    final stamp = DateTime.now().millisecondsSinceEpoch;
    if (kIsWeb) return Uri.base.resolve('/version.json?t=$stamp');
    return Uri.parse('$_site/download/${widget.apkName!.replaceAll('.apk', '.json')}?t=$stamp');
  }

  Future<void> _check() async {
    try {
      final res = await http.get(_versionUri).timeout(const Duration(seconds: 10));
      if (res.statusCode != 200) return;
      final build = (jsonDecode(res.body) as Map)['build'];
      final n = build is num ? build.toInt() : int.tryParse('$build');
      if (n != null && n > kGwBuild && mounted && n != _available) {
        setState(() {
          _available = n;
          _dismissed = false;
        });
      }
    } catch (_) {
      // Offline or file missing: try again later.
    }
  }

  Future<void> _update() async {
    if (kIsWeb) {
      await launchUrl(Uri.base.replace(queryParameters: {'v': '$_available'}), webOnlyWindowName: '_self');
      return;
    }
    await launchUrl(Uri.parse('$_site/download/${widget.apkName}?v=$_available'), mode: LaunchMode.externalApplication);
  }

  @override
  Widget build(BuildContext context) {
    final show = _available != null && !_dismissed;
    return Column(children: [
      if (show)
        Material(
          color: const Color(0xFF0E1726),
          child: SafeArea(
            bottom: false,
            child: Padding(
              padding: const EdgeInsets.fromLTRB(16, 8, 8, 8),
              child: Row(children: [
                const Icon(Icons.system_update_outlined, color: Colors.white, size: 20),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    kIsWeb ? 'A new version of Grazetech Workforce is available.' : 'New app version available.',
                    style: const TextStyle(color: Colors.white, fontSize: 13.5, fontWeight: FontWeight.w500),
                  ),
                ),
                TextButton(
                  onPressed: () => setState(() => _dismissed = true),
                  child: const Text('Later', style: TextStyle(color: Color(0xFFA7B3C4))),
                ),
                FilledButton(
                  style: FilledButton.styleFrom(minimumSize: const Size(0, 38), padding: const EdgeInsets.symmetric(horizontal: 14)),
                  onPressed: _update,
                  child: Text(kIsWeb ? 'Refresh' : 'Update'),
                ),
              ]),
            ),
          ),
        ),
      Expanded(child: widget.child),
    ]);
  }
}

/// Small "Build 123" label for About/Profile screens.
class BuildLabel extends StatelessWidget {
  const BuildLabel({super.key});

  @override
  Widget build(BuildContext context) =>
      GwPill(kGwBuild == 0 ? 'Development build' : 'Version build $kGwBuild');
}
