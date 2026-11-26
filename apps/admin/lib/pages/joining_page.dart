import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

import 'joining_form_page.dart';

/// New Joining: Draft and Completed lists. Completing a record issues the permanent Employee ID.
class JoiningPage extends StatefulWidget {
  const JoiningPage({super.key, required this.session});
  final EafsSession session;

  @override
  State<JoiningPage> createState() => _JoiningPageState();
}

class _JoiningPageState extends State<JoiningPage> {
  String _status = 'DRAFT';
  String _query = '';
  int _version = 0;

  Future<List<Map<String, dynamic>>> _load() async {
    final data = await widget.session.api
        .get('/api/v1/joining', query: {'status': _status, 'q': _query, 'limit': '100'}) as Map;
    return List<Map<String, dynamic>>.from((data['records'] as List).map((e) => Map<String, dynamic>.from(e as Map)));
  }

  Future<void> _open(String? id) async {
    await Navigator.of(context)
        .push(MaterialPageRoute(builder: (_) => JoiningFormPage(session: widget.session, joiningId: id)));
    setState(() => _version++);
  }

  @override
  Widget build(BuildContext context) {
    return Column(children: [
      Padding(
        padding: const EdgeInsets.fromLTRB(EafsSpace.xxl, EafsSpace.xxl, EafsSpace.xxl, EafsSpace.md),
        child: Wrap(spacing: 12, runSpacing: 12, crossAxisAlignment: WrapCrossAlignment.center, children: [
          const SizedBox(
            width: 260,
            child: Text('New joining', style: TextStyle(fontSize: 24, fontWeight: FontWeight.w700, letterSpacing: -0.3)),
          ),
          SegmentedButton<String>(
            segments: const [
              ButtonSegment(value: 'DRAFT', label: Text('Drafts'), icon: Icon(Icons.edit_note)),
              ButtonSegment(value: 'COMPLETE', label: Text('Completed'), icon: Icon(Icons.verified_outlined)),
            ],
            selected: {_status},
            onSelectionChanged: (s) => setState(() {
              _status = s.first;
              _version++;
            }),
          ),
          SizedBox(
            width: 240,
            child: TextField(
              decoration: const InputDecoration(prefixIcon: Icon(Icons.search), hintText: 'Name, email or ID'),
              onSubmitted: (v) => setState(() {
                _query = v.trim();
                _version++;
              }),
            ),
          ),
          FilledButton.icon(
            style: FilledButton.styleFrom(minimumSize: const Size(0, 44)),
            onPressed: () => _open(null),
            icon: const Icon(Icons.person_add_alt),
            label: const Text('New joining form'),
          ),
        ]),
      ),
      Expanded(
        child: AsyncView<List<Map<String, dynamic>>>(
          key: ValueKey('$_status-$_query-$_version'),
          load: _load,
          builder: (context, rows, reload) {
            if (rows.isEmpty) {
              return EmptyState(
                  icon: Icons.person_add_alt,
                  title: _status == 'DRAFT' ? 'No drafts' : 'No completed joinings',
                  message: _status == 'DRAFT' ? 'Start with "New joining form".' : null);
            }
            return RefreshIndicator(
              onRefresh: reload,
              child: ListView.separated(
                padding: const EdgeInsets.fromLTRB(EafsSpace.xxl, 0, EafsSpace.xxl, EafsSpace.xxl),
                itemCount: rows.length,
                separatorBuilder: (_, __) => const SizedBox(height: 8),
                itemBuilder: (context, i) {
                  final r = rows[i];
                  final name = '${r['name']}'.isEmpty ? 'Unnamed draft' : '${r['name']}';
                  return EafsCard(
                    padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
                    onTap: () => _open('${r['id']}'),
                    child: Row(children: [
                      Expanded(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text(name, style: const TextStyle(fontWeight: FontWeight.w600)),
                          Text(
                              [
                                if (r['employee_code'] != null) '${r['employee_code']}',
                                if ('${r['email']}'.isNotEmpty) '${r['email']}',
                                if ('${r['branch_name']}'.isNotEmpty) '${r['branch_name']}',
                                'Updated ${fmtDate(r['updated_at'])}',
                              ].join(' · '),
                              style: const TextStyle(color: EafsColors.muted, fontSize: 12)),
                        ]),
                      ),
                      StatusChip(r['status'] == 'COMPLETE' ? EafsStatus.approved : EafsStatus.calculated,
                          label: r['status'] == 'COMPLETE' ? 'Completed' : 'Draft'),
                    ]),
                  );
                },
              ),
            );
          },
        ),
      ),
    ]);
  }
}
