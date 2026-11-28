import 'package:eafs_admin/pages/salary_page.dart';
import 'package:eafs_admin/shell.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('salary amounts use Indian grouping', () {
    expect(rupees('612400.00'), '₹ 6,12,400');
    expect(rupees('800.50'), '₹ 800.50');
    expect(rupees(null), '—');
  });

  test('Step 7 modules are real pages (Manager-only where needed)', () {
    final byLabel = {for (final m in adminModules) m.label: m};
    expect(byLabel['Salary']!.managerOnly, isTrue);
    expect(byLabel['Branch Transfers']!.managerOnly, isTrue);
    expect(byLabel['Reports & Downloads']!.managerOnly, isFalse);
  });
}
