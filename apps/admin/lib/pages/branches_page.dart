import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';
import 'package:geolocator/geolocator.dart';

/// Branches with their letter signatory (who signs relieving and experience letters).
class BranchesPage extends StatelessWidget {
  const BranchesPage({super.key, required this.session});
  final EafsSession session;

  Future<List<Map<String, dynamic>>> _load() async {
    final rows = await session.api.get('/api/v1/branches') as List;
    return rows.map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  @override
  Widget build(BuildContext context) {
    return AsyncView<List<Map<String, dynamic>>>(
      load: _load,
      builder: (context, rows, reload) {
        return RefreshIndicator(
          onRefresh: reload,
          child: ListView(padding: const EdgeInsets.all(EafsSpace.xxl), children: [
            const Text('Branches', style: TextStyle(fontSize: 24, fontWeight: FontWeight.w700, letterSpacing: -0.3)),
            const SizedBox(height: 4),
            const Text('Each branch names who signs its relieving letters and experience certificates.',
                style: TextStyle(color: EafsColors.muted)),
            const SizedBox(height: EafsSpace.xl),
            if (rows.isEmpty) const EmptyState(icon: Icons.apartment_outlined, title: 'No branches yet'),
            for (final b in rows)
              Padding(
                padding: const EdgeInsets.only(bottom: 10),
                child: EafsCard(
                  child: Row(children: [
                    Container(
                      width: 44,
                      height: 44,
                      decoration: BoxDecoration(color: EafsColors.primarySoft, borderRadius: BorderRadius.circular(14)),
                      child: const Icon(Icons.apartment_outlined, color: EafsColors.primary),
                    ),
                    const SizedBox(width: 14),
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Row(children: [
                          Text('${b['name']}', style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 15)),
                          if (b['active'] == false) ...[
                            const SizedBox(width: 8),
                            const StatusChip(EafsStatus.relieved, label: 'Inactive'),
                          ],
                        ]),
                        const SizedBox(height: 2),
                        Text('${b['employee_count'] ?? 0} employees · HR/Admin: ${b['location_admin'] ?? 'not assigned'}',
                            style: const TextStyle(color: EafsColors.muted, fontSize: 12)),
                        const SizedBox(height: 6),
                        Text(
                          b['letter_signatory_name'] == null
                              ? 'Letter signatory: not set (letters cannot be issued)'
                              : 'Letter signatory: ${b['letter_signatory_name']}, ${b['letter_signatory_title']}',
                          style: TextStyle(
                              fontSize: 13,
                              fontWeight: FontWeight.w500,
                              color: b['letter_signatory_name'] == null ? EafsColors.warningInk : EafsColors.body),
                        ),
                        const SizedBox(height: 4),
                        Text(
                          b['latitude'] == null
                              ? 'Office location: not set (distance and "Out of range" not shown)'
                              : 'Office location: ${b['latitude']}, ${b['longitude']} · radius ${b['geofence_m'] ?? 150} m',
                          style: TextStyle(fontSize: 13, color: b['latitude'] == null ? EafsColors.warningInk : EafsColors.body),
                        ),
                      ]),
                    ),
                    OutlinedButton(
                      onPressed: () async {
                        final saved = await showDialog<bool>(
                            context: context, builder: (_) => _GeofenceDialog(session: session, branch: b));
                        if (saved == true) reload();
                      },
                      child: const Text('Office location'),
                    ),
                    const SizedBox(width: 8),
                    OutlinedButton(
                      onPressed: () async {
                        final saved = await showDialog<bool>(
                            context: context, builder: (_) => _SignatoryDialog(session: session, branch: b));
                        if (saved == true) reload();
                      },
                      child: const Text('Set signatory'),
                    ),
                  ]),
                ),
              ),
          ]),
        );
      },
    );
  }
}

class _SignatoryDialog extends StatefulWidget {
  const _SignatoryDialog({required this.session, required this.branch});
  final EafsSession session;
  final Map<String, dynamic> branch;

  @override
  State<_SignatoryDialog> createState() => _SignatoryDialogState();
}

class _SignatoryDialogState extends State<_SignatoryDialog> {
  late final _name = TextEditingController(text: '${widget.branch['letter_signatory_name'] ?? ''}');
  late final _title = TextEditingController(text: '${widget.branch['letter_signatory_title'] ?? ''}');
  bool _busy = false;

  @override
  void dispose() {
    _name.dispose();
    _title.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() => _busy = true);
    try {
      await widget.session.api.put('/api/v2/branches/${widget.branch['id']}/letter-signatory',
          {'name': _name.text.trim(), 'title': _title.text.trim()});
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text('Letter signatory · ${widget.branch['name']}'),
      content: SizedBox(
        width: 420,
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          TextField(controller: _name, decoration: const InputDecoration(labelText: 'Name', hintText: 'e.g. Meena Sundaram')),
          const SizedBox(height: 12),
          TextField(
              controller: _title,
              decoration: const InputDecoration(labelText: 'Designation', hintText: 'e.g. Branch Manager')),
        ]),
      ),
      actions: [
        TextButton(onPressed: _busy ? null : () => Navigator.of(context).pop(false), child: const Text('Cancel')),
        FilledButton(
            style: FilledButton.styleFrom(minimumSize: const Size(0, 44)),
            onPressed: _busy ? null : _save,
            child: Text(_busy ? 'Saving…' : 'Save')),
      ],
    );
  }
}

/// Office location for distance and the "Out of range" tag. Punches are never blocked by it.
class _GeofenceDialog extends StatefulWidget {
  const _GeofenceDialog({required this.session, required this.branch});
  final EafsSession session;
  final Map<String, dynamic> branch;

  @override
  State<_GeofenceDialog> createState() => _GeofenceDialogState();
}

class _GeofenceDialogState extends State<_GeofenceDialog> {
  late final _lat = TextEditingController(text: '${widget.branch['latitude'] ?? ''}');
  late final _lon = TextEditingController(text: '${widget.branch['longitude'] ?? ''}');
  late final _radius = TextEditingController(text: '${widget.branch['geofence_m'] ?? 150}');
  final _query = TextEditingController();
  bool _busy = false;
  bool _searching = false;
  bool _locating = false;
  List<Map<String, dynamic>> _results = const [];
  String? _picked;

  @override
  void dispose() {
    _lat.dispose();
    _lon.dispose();
    _radius.dispose();
    _query.dispose();
    super.dispose();
  }

  void _use(double lat, double lon, String label) {
    setState(() {
      _lat.text = lat.toStringAsFixed(6);
      _lon.text = lon.toStringAsFixed(6);
      _picked = label;
      _results = const [];
    });
  }

  Future<void> _search() async {
    final q = _query.text.trim();
    if (q.length < 3) return;
    setState(() => _searching = true);
    try {
      final rows = await widget.session.api.get('/api/v1/branches/geo/search', query: {'q': q}) as List;
      setState(() => _results = rows.map((e) => Map<String, dynamic>.from(e as Map)).toList());
      if (_results.isEmpty && mounted) showMessage(context, 'No places found. Try the area or city name.');
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _searching = false);
    }
  }

  Future<void> _current() async {
    setState(() => _locating = true);
    try {
      var permission = await Geolocator.checkPermission();
      if (permission == LocationPermission.denied) permission = await Geolocator.requestPermission();
      if (permission == LocationPermission.denied || permission == LocationPermission.deniedForever) {
        throw Exception('Allow location access to use your current location.');
      }
      final p = await Geolocator.getCurrentPosition(
          locationSettings: const LocationSettings(accuracy: LocationAccuracy.high, timeLimit: Duration(seconds: 25)));
      _use(p.latitude, p.longitude, 'Your current location (±${p.accuracy.round()} m)');
    } catch (e) {
      if (mounted) showMessage(context, 'Could not get your location. Stand in the office with location turned on, or search the address.', error: true);
    } finally {
      if (mounted) setState(() => _locating = false);
    }
  }

  Future<void> _save() async {
    final lat = double.tryParse(_lat.text.trim());
    final lon = double.tryParse(_lon.text.trim());
    final radius = int.tryParse(_radius.text.trim());
    if (lat == null || lon == null || lat.abs() > 90 || lon.abs() > 180) {
      showMessage(context, 'Enter a valid latitude (-90 to 90) and longitude (-180 to 180).', error: true);
      return;
    }
    if (radius == null || radius < 20 || radius > 5000) {
      showMessage(context, 'Radius must be between 20 and 5000 metres.', error: true);
      return;
    }
    setState(() => _busy = true);
    try {
      await widget.session.api.put('/api/v1/branches/${widget.branch['id']}/geofence',
          {'latitude': lat, 'longitude': lon, 'geofence_m': radius});
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    const number = TextInputType.numberWithOptions(decimal: true, signed: true);
    return AlertDialog(
      title: Text('Office location · ${widget.branch['name']}'),
      content: SizedBox(
        width: 460,
        child: SingleChildScrollView(child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          SizedBox(
            width: double.infinity,
            child: OutlinedButton.icon(
              onPressed: _locating ? null : _current,
              icon: _locating
                  ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.my_location),
              label: const Text('Use my current location (stand in the office)'),
            ),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _query,
            textInputAction: TextInputAction.search,
            onSubmitted: (_) => _search(),
            decoration: InputDecoration(
              labelText: 'Or search the office address',
              hintText: 'e.g. Grazetech, Palayamkottai, Tirunelveli',
              suffixIcon: _searching
                  ? const Padding(padding: EdgeInsets.all(12), child: SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)))
                  : IconButton(icon: const Icon(Icons.search), onPressed: _search, tooltip: 'Search'),
            ),
          ),
          for (final r in _results)
            ListTile(
              dense: true,
              leading: const Icon(Icons.place_outlined),
              title: Text('${r['name']}', maxLines: 2, overflow: TextOverflow.ellipsis),
              onTap: () => _use((r['latitude'] as num).toDouble(), (r['longitude'] as num).toDouble(), '${r['name']}'),
            ),
          if (_picked != null)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: GwPill('Selected: $_picked', tone: GwTone.success),
            ),
          const SizedBox(height: 12),
          Text('Coordinates (filled automatically; you can also paste them from Google Maps):',
              style: TextStyle(fontSize: 12.5, color: context.gw.muted)),
          const SizedBox(height: 8),
          TextField(controller: _lat, keyboardType: number, decoration: const InputDecoration(labelText: 'Latitude', hintText: 'e.g. 8.7139')),
          const SizedBox(height: 12),
          TextField(controller: _lon, keyboardType: number, decoration: const InputDecoration(labelText: 'Longitude', hintText: 'e.g. 77.7567')),
          const SizedBox(height: 12),
          TextField(
              controller: _radius,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(labelText: 'Radius (metres)', hintText: '150')),
        ])),
      ),
      actions: [
        TextButton(onPressed: _busy ? null : () => Navigator.of(context).pop(false), child: const Text('Cancel')),
        FilledButton(
            style: FilledButton.styleFrom(minimumSize: const Size(0, 44)),
            onPressed: _busy ? null : _save,
            child: Text(_busy ? 'Saving…' : 'Save')),
      ],
    );
  }
}
