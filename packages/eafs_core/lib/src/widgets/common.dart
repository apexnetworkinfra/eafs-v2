import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../theme/tokens.dart';

/// White rounded card with soft shadow, as in the screen designs.
class EafsCard extends StatelessWidget {
  const EafsCard({super.key, required this.child, this.padding = const EdgeInsets.all(EafsSpace.lg), this.onTap});
  final Widget child;
  final EdgeInsetsGeometry padding;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final body = Padding(padding: padding, child: child);
    return Container(
      decoration: BoxDecoration(
        color: EafsColors.surface,
        borderRadius: BorderRadius.circular(EafsRadius.card),
        boxShadow: const [BoxShadow(color: Color(0x0F0F172A), blurRadius: 3, offset: Offset(0, 1))],
      ),
      child: onTap == null
          ? body
          : Material(
              color: Colors.transparent,
              borderRadius: BorderRadius.circular(EafsRadius.card),
              child: InkWell(borderRadius: BorderRadius.circular(EafsRadius.card), onTap: onTap, child: body)),
    );
  }
}

class EmptyState extends StatelessWidget {
  const EmptyState({super.key, required this.icon, required this.title, this.message});
  final IconData icon;
  final String title;
  final String? message;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(EafsSpace.xxxl),
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Container(
            width: 64,
            height: 64,
            decoration: BoxDecoration(color: EafsColors.primarySoft, borderRadius: BorderRadius.circular(20)),
            child: Icon(icon, color: EafsColors.primary, size: 30),
          ),
          const SizedBox(height: EafsSpace.lg),
          Text(title, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600), textAlign: TextAlign.center),
          if (message != null) ...[
            const SizedBox(height: EafsSpace.sm),
            Text(message!, style: const TextStyle(color: EafsColors.muted), textAlign: TextAlign.center),
          ],
        ]),
      ),
    );
  }
}

/// Loads data once (and on retry) and shows loading / error / content consistently.
class AsyncView<T> extends StatefulWidget {
  const AsyncView({super.key, required this.load, required this.builder});
  final Future<T> Function() load;
  final Widget Function(BuildContext context, T data, Future<void> Function() reload) builder;

  @override
  State<AsyncView<T>> createState() => _AsyncViewState<T>();
}

class _AsyncViewState<T> extends State<AsyncView<T>> {
  late Future<T> _future = widget.load();

  Future<void> _reload() async {
    setState(() => _future = widget.load());
    try {
      await _future;
    } catch (_) {
      // Shown by the builder below.
    }
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<T>(
      future: _future,
      builder: (context, snap) {
        if (snap.connectionState != ConnectionState.done) {
          return const Center(child: Padding(padding: EdgeInsets.all(32), child: CircularProgressIndicator()));
        }
        if (snap.hasError) {
          return EmptyState(
              icon: Icons.cloud_off_outlined,
              title: 'Could not load',
              message: '${snap.error}\n\nPull down or tap retry.');
        }
        return widget.builder(context, snap.data as T, _reload);
      },
    );
  }
}

void showMessage(BuildContext context, Object message, {bool error = false}) {
  final text = message is EafsApiException ? message.message : '$message';
  ScaffoldMessenger.of(context).showSnackBar(SnackBar(
    content: Text(text),
    backgroundColor: error ? EafsColors.dangerInk : EafsColors.ink,
    behavior: SnackBarBehavior.floating,
  ));
}

class InfoRow extends StatelessWidget {
  const InfoRow(this.label, this.value, {super.key});
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        SizedBox(width: 130, child: Text(label, style: const TextStyle(color: EafsColors.muted, fontSize: 13))),
        Expanded(child: Text(value.isEmpty ? '—' : value, style: const TextStyle(fontWeight: FontWeight.w500))),
      ]),
    );
  }
}
