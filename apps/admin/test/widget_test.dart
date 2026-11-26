import 'package:eafs_admin/shell.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('HR/Admin modules exclude Manager-only areas', () {
    final managerOnly = adminModules.where((m) => m.managerOnly).map((m) => m.label).toSet();
    expect(managerOnly, containsAll(<String>['Branches', 'Salary', 'Branch Transfers', 'HR/Admin Accounts']));
    expect(adminModules.first.label, 'Dashboard');
  });

  test('phone bottom bar uses the brief: Home, Attendance, Employees, Reports (+ More)', () {
    expect(mobileTabs.values.toList(), ['Home', 'Attendance', 'Employees', 'Reports']);
    final labels = adminModules.map((m) => m.label).toSet();
    expect(labels.containsAll(mobileTabs.keys), isTrue);
  });

  test('sidebar groups follow the brief order', () {
    final groups = <String>[];
    for (final m in adminModules) {
      if (!groups.contains(m.group)) groups.add(m.group);
    }
    expect(groups, ['Workspace', 'People', 'Operations', 'Administration', 'Insights', 'Configuration']);
  });
}
