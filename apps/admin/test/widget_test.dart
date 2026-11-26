import 'package:eafs_admin/shell.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('HR/Admin modules exclude Manager-only areas', () {
    final managerOnly = adminModules.where((m) => m.managerOnly).map((m) => m.label).toSet();
    expect(managerOnly, containsAll(<String>['Branches', 'Salary', 'Branch transfers', 'HR/Admin accounts']));
    expect(adminModules.first.label, 'Dashboard');
  });
}
