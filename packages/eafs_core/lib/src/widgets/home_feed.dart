import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../format.dart';
import '../theme/tokens.dart';
import 'brand.dart';
import 'common.dart';

const _categories = <String, (String, IconData, GwTone)>{
  'GENERAL': ('General', Icons.campaign_outlined, GwTone.brand),
  'HOLIDAY': ('Holiday', Icons.beach_access_outlined, GwTone.success),
  'POLICY': ('Policy', Icons.gavel_outlined, GwTone.info),
  'EVENT': ('Event', Icons.celebration_outlined, GwTone.brand),
  'URGENT': ('Urgent', Icons.priority_high, GwTone.danger),
};

(String, IconData, GwTone) announcementCategory(dynamic c) => _categories['$c'] ?? _categories['GENERAL']!;

String _firstName(dynamic name) => '${name ?? ''}'.trim().split(RegExp(r'\s+')).first;

/// Home feed: birthday wish, team birthdays, latest announcements and the next holidays.
/// Reloads whenever [refresh] changes (pull to refresh on the parent).
class HomeFeed extends StatefulWidget {
  const HomeFeed({super.key, required this.api, required this.userName, this.refresh = 0});
  final EafsApiClient api;
  final String userName;
  final int refresh;

  @override
  State<HomeFeed> createState() => _HomeFeedState();
}

class _HomeFeedState extends State<HomeFeed> {
  Map<String, dynamic>? _data;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(HomeFeed old) {
    super.didUpdateWidget(old);
    if (old.refresh != widget.refresh) _load();
  }

  Future<void> _load() async {
    try {
      final d = await widget.api.get('/api/v1/announcements/home');
      if (mounted) setState(() => _data = Map<String, dynamic>.from(d as Map));
    } catch (_) {
      // The feed is optional; the punch screen must always work.
    }
  }

  List<Map<String, dynamic>> _list(String key) =>
      ((_data?[key] as List?) ?? const []).map((e) => Map<String, dynamic>.from(e as Map)).toList();

  @override
  Widget build(BuildContext context) {
    final d = _data;
    if (d == null) return const SizedBox.shrink();
    final c = context.gw;
    final others = _list('birthdays_today').where((b) => b['is_me'] != true).toList();
    final news = _list('announcements');
    final holidays = _list('holidays');
    final upcoming = _list('upcoming_birthdays');
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (d['my_birthday'] == true) ...[_BirthdayWish(name: _firstName(widget.userName)), const SizedBox(height: 16)],
      if (others.isNotEmpty) ...[
        EafsCard(
          child: Row(children: [
            const GwIconTile(Icons.cake_outlined, tone: GwTone.warning, size: 40),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('Birthday today', style: TextStyle(fontSize: 12, color: c.muted, fontWeight: FontWeight.w600)),
                const SizedBox(height: 2),
                Text(others.map((b) => b['name']).join(', '), style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 15)),
                Text('Send your wishes!', style: TextStyle(fontSize: 12.5, color: c.muted)),
              ]),
            ),
          ]),
        ),
        const SizedBox(height: 16),
      ],
      if (news.isNotEmpty) ...[
        _Header(title: 'Announcements', action: 'See all', onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => AnnouncementsPage(api: widget.api)))),
        EafsCard(
          padding: EdgeInsets.zero,
          child: Column(children: [
            for (var i = 0; i < news.length && i < 3; i++) ...[
              if (i > 0) Divider(height: 1, color: c.border),
              AnnouncementTile(item: news[i]),
            ],
          ]),
        ),
        const SizedBox(height: 16),
      ],
      if (holidays.isNotEmpty) ...[
        _Header(title: 'Upcoming holidays', action: 'All holidays', onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => HolidaysPage(api: widget.api)))),
        EafsCard(
          padding: EdgeInsets.zero,
          child: Column(children: [
            for (var i = 0; i < holidays.length && i < 3; i++) ...[
              if (i > 0) Divider(height: 1, color: c.border),
              HolidayTile(item: holidays[i]),
            ],
          ]),
        ),
        const SizedBox(height: 16),
      ],
      if (upcoming.isNotEmpty) ...[
        const _Header(title: 'Birthdays this month'),
        EafsCard(
          child: Wrap(spacing: 8, runSpacing: 8, children: [
            for (final b in upcoming.take(6))
              GwPill('${_firstName(b['name'])} · ${_short(b['date'])}', tone: GwTone.neutral),
          ]),
        ),
      ],
    ]);
  }
}

String _short(dynamic value) {
  final d = parseDate(value);
  if (d == null) return '';
  const m = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return '${d.day} ${m[d.month - 1]}';
}

class _Header extends StatelessWidget {
  const _Header({required this.title, this.action, this.onTap});
  final String title;
  final String? action;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(bottom: 8, left: 2),
        child: Row(children: [
          Expanded(child: Text(title, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700))),
          if (action != null) TextButton(onPressed: onTap, child: Text(action!)),
        ]),
      );
}

class _BirthdayWish extends StatelessWidget {
  const _BirthdayWish({required this.name});
  final String name;

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.all(20),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(EafsRadius.card),
          gradient: const LinearGradient(colors: [Color(0xFF1E3A8A), Color(0xFF7C3AED)], begin: Alignment.topLeft, end: Alignment.bottomRight),
        ),
        child: Row(children: [
          const Text('🎂', style: TextStyle(fontSize: 40)),
          const SizedBox(width: 16),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('Happy birthday, $name!', style: const TextStyle(color: Colors.white, fontSize: 19, fontWeight: FontWeight.w700)),
              const SizedBox(height: 4),
              const Text('Wishing you a wonderful year ahead from everyone at Grazetech.',
                  style: TextStyle(color: Color(0xFFE0E7FF), fontSize: 13.5, height: 1.35)),
            ]),
          ),
        ]),
      );
}

class AnnouncementTile extends StatelessWidget {
  const AnnouncementTile({super.key, required this.item, this.trailing});
  final Map<String, dynamic> item;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final cat = announcementCategory(item['category']);
    final body = '${item['body'] ?? ''}'.trim();
    return InkWell(
      onTap: () => showModalBottomSheet<void>(
        context: context,
        isScrollControlled: true,
        showDragHandle: true,
        builder: (_) => SafeArea(
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(24, 0, 24, 24),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              GwPill(cat.$1, tone: cat.$3),
              const SizedBox(height: 12),
              Text('${item['title']}', style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w700)),
              const SizedBox(height: 6),
              Text('${item['posted_by'] ?? ''} · ${fmtDate(item['created_at'])}${item['branch_name'] != null ? ' · ${item['branch_name']}' : ''}',
                  style: TextStyle(fontSize: 12.5, color: c.muted)),
              if (body.isNotEmpty) ...[const SizedBox(height: 16), SelectableText(body, style: const TextStyle(fontSize: 15, height: 1.5))],
            ]),
          ),
        ),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          GwIconTile(cat.$2, tone: cat.$3, size: 36),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                if (item['pinned'] == true) ...[Icon(Icons.push_pin, size: 14, color: c.accent), const SizedBox(width: 4)],
                Expanded(child: Text('${item['title']}', maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w600))),
              ]),
              if (body.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 2),
                  child: Text(body, maxLines: 2, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 13, color: c.muted)),
                ),
              const SizedBox(height: 4),
              Text('${fmtDate(item['created_at'])}${item['branch_name'] != null ? ' · ${item['branch_name']}' : ''}',
                  style: TextStyle(fontSize: 11.5, color: c.muted)),
            ]),
          ),
          if (trailing != null) trailing!,
        ]),
      ),
    );
  }
}

class HolidayTile extends StatelessWidget {
  const HolidayTile({super.key, required this.item, this.trailing});
  final Map<String, dynamic> item;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final d = parseDate(item['holiday_date']);
    const m = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];
    final past = d != null && d.isBefore(DateTime.now().subtract(const Duration(days: 1)));
    return Opacity(
      opacity: past ? .5 : 1,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
        child: Row(children: [
          Container(
            width: 46,
            padding: const EdgeInsets.symmetric(vertical: 6),
            decoration: BoxDecoration(color: GwTone.success.bg(context), borderRadius: BorderRadius.circular(10)),
            child: Column(children: [
              Text(d == null ? '' : m[d.month - 1], style: TextStyle(fontSize: 10.5, fontWeight: FontWeight.w700, color: GwTone.success.fg(context))),
              Text(d == null ? '' : '${d.day}', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: GwTone.success.fg(context))),
            ]),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${item['name']}', style: const TextStyle(fontWeight: FontWeight.w600)),
              Text([if (d != null) fmtDay(d), item['branch_id'] == null ? 'All branches' : '${item['branch_name'] ?? 'Branch holiday'}'].join(' · '),
                  style: TextStyle(fontSize: 12.5, color: c.muted)),
            ]),
          ),
          if (trailing != null) trailing!,
        ]),
      ),
    );
  }
}

/// Full list of announcements (read-only).
class AnnouncementsPage extends StatefulWidget {
  const AnnouncementsPage({super.key, required this.api});
  final EafsApiClient api;

  @override
  State<AnnouncementsPage> createState() => _AnnouncementsPageState();
}

class _AnnouncementsPageState extends State<AnnouncementsPage> {
  List<Map<String, dynamic>>? _items;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final rows = await widget.api.get('/api/v1/announcements') as List;
      if (mounted) setState(() => _items = rows.map((e) => Map<String, dynamic>.from(e as Map)).toList());
    } catch (e) {
      if (mounted) showMessage(context, e, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final items = _items;
    return Scaffold(
      appBar: AppBar(title: const Text('Announcements')),
      body: items == null
          ? const Center(child: CircularProgressIndicator())
          : RefreshIndicator(
              onRefresh: _load,
              child: items.isEmpty
                  ? ListView(children: [const SizedBox(height: 120), Center(child: Text('No announcements yet', style: TextStyle(color: c.muted)))])
                  : ListView.separated(
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      itemCount: items.length,
                      separatorBuilder: (_, __) => Divider(height: 1, color: c.border),
                      itemBuilder: (_, i) => AnnouncementTile(item: items[i]),
                    ),
            ),
    );
  }
}

/// This year's holiday calendar (read-only).
class HolidaysPage extends StatefulWidget {
  const HolidaysPage({super.key, required this.api});
  final EafsApiClient api;

  @override
  State<HolidaysPage> createState() => _HolidaysPageState();
}

class _HolidaysPageState extends State<HolidaysPage> {
  int _year = DateTime.now().year;
  List<Map<String, dynamic>>? _items;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _items = null);
    try {
      final rows = await widget.api.get('/api/v1/shifts/holidays', query: {'start': '$_year-01-01', 'end': '$_year-12-31'}) as List;
      final list = rows.map((e) => Map<String, dynamic>.from(e as Map)).where((h) => h['active'] != false).toList();
      if (mounted) setState(() => _items = list);
    } catch (e) {
      if (mounted) {
        setState(() => _items = const []);
        showMessage(context, e, error: true);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.gw;
    final items = _items;
    return Scaffold(
      appBar: AppBar(title: const Text('Holidays'), actions: [
        IconButton(onPressed: () { _year--; _load(); }, icon: const Icon(Icons.chevron_left)),
        Center(child: Text('$_year', style: const TextStyle(fontWeight: FontWeight.w600))),
        IconButton(onPressed: () { _year++; _load(); }, icon: const Icon(Icons.chevron_right)),
      ]),
      body: items == null
          ? const Center(child: CircularProgressIndicator())
          : items.isEmpty
              ? Center(child: Text('No holidays published for $_year', style: TextStyle(color: c.muted)))
              : ListView.separated(
                  padding: const EdgeInsets.symmetric(vertical: 8),
                  itemCount: items.length,
                  separatorBuilder: (_, __) => Divider(height: 1, color: c.border),
                  itemBuilder: (_, i) => HolidayTile(item: items[i]),
                ),
    );
  }
}
