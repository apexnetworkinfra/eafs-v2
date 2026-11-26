import 'package:eafs_core/eafs_core.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('duration and time formatting', () {
    expect(fmtDuration(const Duration(hours: 8, minutes: 2)), '8h 02m');
    expect(fmtTime(null), '--:--');
    expect(EafsUser({'name': 'Ravi Kumar', 'role': 'EMPLOYEE'}).initials, 'RK');
  });
}
