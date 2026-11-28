import 'dart:typed_data';

import 'package:eafs_core/eafs_core.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';

/// Picks a bill: camera, gallery or a PDF.
Future<PickedBill?> pickBill(BuildContext context) async {
  final choice = await showModalBottomSheet<String>(
    context: context,
    showDragHandle: true,
    builder: (context) => SafeArea(
      child: Column(mainAxisSize: MainAxisSize.min, children: [
        ListTile(leading: const Icon(Icons.photo_camera_outlined), title: const Text('Take a photo'), onTap: () => Navigator.pop(context, 'camera')),
        ListTile(leading: const Icon(Icons.photo_library_outlined), title: const Text('Choose a photo'), onTap: () => Navigator.pop(context, 'gallery')),
        ListTile(leading: const Icon(Icons.picture_as_pdf_outlined), title: const Text('Choose a PDF'), onTap: () => Navigator.pop(context, 'pdf')),
      ]),
    ),
  );
  if (choice == null) return null;
  if (choice == 'pdf') {
    final picked = await FilePicker.platform.pickFiles(type: FileType.custom, allowedExtensions: ['pdf'], withData: true);
    final f = picked?.files.single;
    return f?.bytes == null ? null : PickedBill(f!.bytes!, 'application/pdf', f.name);
  }
  final photo = await ImagePicker().pickImage(source: choice == 'camera' ? ImageSource.camera : ImageSource.gallery, maxWidth: 1600, imageQuality: 85);
  if (photo == null) return null;
  final bytes = await photo.readAsBytes();
  final png = photo.name.toLowerCase().endsWith('.png');
  return PickedBill(bytes, png ? 'image/png' : 'image/jpeg', photo.name);
}

/// My expense claims and New claim.
class ExpensesPage extends StatefulWidget {
  const ExpensesPage({super.key, required this.session});
  final EafsSession session;

  @override
  State<ExpensesPage> createState() => _ExpensesPageState();
}

class _ExpensesPageState extends State<ExpensesPage> {
  int _version = 0;

  EafsApiClient get _api => widget.session.api;

  Future<List<Map<String, dynamic>>> _load() async {
    final r = await _api.get('/api/v1/expenses', query: {'limit': '50'}) as Map;
    return (r['records'] as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<void> _new() async {
    final sent = await showNewClaimSheet(context, _api, pickBill);
    if (sent == true && mounted) {
      showMessage(context, 'Claim sent to HR');
      setState(() => _version++);
    }
  }

  Future<void> _cancel(Map r) async {
    try {
      await _api.post('/api/v1/expenses/${r['id']}/cancel', {});
      if (mounted) setState(() => _version++);
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    return Scaffold(
      appBar: AppBar(title: const Text('Expense claims')),
      floatingActionButton: FloatingActionButton.extended(onPressed: _new, tooltip: 'New claim', icon: const Icon(Icons.add), label: const Text('New claim')),
      body: AsyncView<List<Map<String, dynamic>>>(
        key: ValueKey(_version),
        load: _load,
        builder: (context, rows, reload) {
          final pending = rows.where((r) => r['status'] == 'PENDING').fold<num>(0, (s, r) => s + toNum(r['amount']));
          return RefreshIndicator(
            onRefresh: reload,
            child: ListView(padding: const EdgeInsets.fromLTRB(EafsSpace.xl, EafsSpace.lg, EafsSpace.xl, 96), children: [
              Text('Approved claims are paid with that month’s salary. Pending: ${inr(pending)}', style: TextStyle(color: c.muted)),
              const SizedBox(height: EafsSpace.md),
              if (rows.isEmpty)
                const EmptyState(icon: Icons.receipt_long_outlined, title: 'No claims yet', message: 'Tap New claim and attach the bill.')
              else
                for (final r in rows)
                  Padding(
                    padding: const EdgeInsets.only(bottom: EafsSpace.sm + 2),
                    child: ExpenseClaimCard(r,
                        onBill: () => showBill(context, _api, r), onCancel: r['status'] == 'PENDING' ? () => _cancel(r) : null),
                  ),
            ]),
          );
        },
      ),
    );
  }
}

/// Front-camera photo for the face-check reference.
Future<Uint8List?> takeReferencePhoto(BuildContext context) async {
  final photo = await ImagePicker().pickImage(source: ImageSource.camera, preferredCameraDevice: CameraDevice.front, maxWidth: 1000, imageQuality: 88);
  return photo == null ? null : await photo.readAsBytes();
}
