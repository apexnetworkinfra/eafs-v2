import 'package:eafs_core/eafs_core.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('leave days, spans and status tones', () {
    expect(fmtDays(2), '2 days');
    expect(fmtDays('0.5'), '0.5 day');
    expect(fmtDays('1.0'), '1 day');
    expect(leaveSpan({'start_date': '2026-11-30', 'end_date': '2026-12-01', 'half': 'NONE'}), '30 Nov – 1 Dec');
    expect(leaveSpan({'start_date': '2026-12-04', 'end_date': '2026-12-04', 'half': 'FIRST'}), '4 Dec · First half');
    expect(statusTone('APPROVED'), GwTone.success);
    expect(statusTone('PENDING'), GwTone.warning);
    expect(statusTone('REJECTED'), GwTone.danger);
    expect(dayStatus('ON_LEAVE').$2, GwTone.info);
  });

  test('idempotency keys are UUID v4 and unique', () {
    final a = newRequestKey();
    expect(RegExp(r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$').hasMatch(a), isTrue);
    expect(newRequestKey(), isNot(a));
  });

  test('expense amounts in rupees with Indian grouping', () {
    expect(inr('612400'), '₹ 6,12,400');
    expect(inr(450.5), '₹ 450.50');
    expect(expenseCategories.keys, ['TRAVEL', 'FUEL', 'FOOD', 'LODGING', 'PARTS', 'OTHER']);
  });
}
