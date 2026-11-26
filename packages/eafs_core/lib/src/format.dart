/// Small date/time formatters (no extra packages). Times are shown in the phone's local zone.
const _months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const _days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

DateTime? parseDate(dynamic value) {
  if (value == null) return null;
  return DateTime.tryParse('$value')?.toLocal();
}

String two(int n) => n.toString().padLeft(2, '0');

/// 26 Nov 2026
String fmtDate(dynamic value) {
  final d = value is DateTime ? value : parseDate(value);
  if (d == null) return '—';
  return '${d.day} ${_months[d.month - 1]} ${d.year}';
}

/// Thu, 26 Nov
String fmtDay(DateTime d) => '${_days[d.weekday - 1]}, ${d.day} ${_months[d.month - 1]}';

/// 09:58
String fmtTime(dynamic value) {
  final d = value is DateTime ? value : parseDate(value);
  if (d == null) return '--:--';
  return '${two(d.hour)}:${two(d.minute)}';
}

/// 8h 02m
String fmtDuration(Duration d) {
  if (d.isNegative) return '0h 00m';
  return '${d.inHours}h ${two(d.inMinutes % 60)}m';
}

String fmtMonth(dynamic value) {
  final d = value is DateTime ? value : parseDate(value);
  if (d == null) return '—';
  const full = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
    'October', 'November', 'December'];
  return '${full[d.month - 1]} ${d.year}';
}

String greeting(DateTime now) => now.hour < 12 ? 'Good morning' : (now.hour < 17 ? 'Good afternoon' : 'Good evening');
