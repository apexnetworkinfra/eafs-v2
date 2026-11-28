import 'package:eafs_admin/pages/expense_claims_page.dart';
import 'package:eafs_admin/pages/live_attendance_page.dart';
import 'package:eafs_admin/shell.dart';
import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('Expense Claims is a module for HR/Admin and the Manager', () {
    final m = adminModules.firstWhere((m) => m.label == 'Expense Claims');
    expect(m.managerOnly, isFalse);
    expect(m.group, 'People');
  });

  test('face pill: OK, mismatch needs review, reviewed', () {
    expect(facePill({'face': {'result': 'MATCH'}})!.label, 'Face OK');
    expect(facePill({'face': {'result': 'MISMATCH'}})!.label, 'Face mismatch — review');
    expect(facePill({'face': {'result': 'MISMATCH', 'reviewed_at': '2026-11-28'}})!.label, 'Face reviewed');
    expect(facePill({'face': null}), isNull);
    expect(needsFaceReview({'face': {'result': 'NO_FACE'}}), isTrue);
  });

  test('HR/Admin cannot decide HR/Admin claims; nobody decides their own', () {
    final hr = EafsSession();
    expect(cannotDecideExpense(hr, {'employee_id': 'x', 'employee_role': 'EMPLOYEE'}), isFalse);
    expect(cannotDecideExpense(hr, {'employee_id': 'x', 'employee_role': 'LOCATION_ADMIN'}), isTrue);
  });

  testWidgets('Premium v2 hero and KPI render on desktop', (tester) async {
    await tester.pumpWidget(MaterialApp(
      theme: EafsTheme.light(),
      home: const Scaffold(
        body: Column(children: [
          GwHero(title: 'Good morning', stats: [GwHeroStat('3', 'late', tone: GwTone.warning)]),
          GwKpi(label: 'Present', value: '42', icon: Icons.check),
        ]),
      ),
    ));
    expect(find.text('Good morning'), findsOneWidget);
    expect(find.text('42'), findsOneWidget);
  });
}
