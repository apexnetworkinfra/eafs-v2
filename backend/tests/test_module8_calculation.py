import unittest
from decimal import Decimal
from app.payroll_calculation import calculate_day,money,EIGHT_HOURS_US

class PayrollCalculationTests(unittest.TestCase):
    def day(self,**changes):
        values=dict(state='COMPLETED',rate='800.00',working_us=EIGHT_HOURS_US,payable_us=EIGHT_HOURS_US);values.update(changes);return calculate_day(**values)
    def policy(self,weekly=True,holiday=True,confirmed=True):return dict(weekly_off_paid=weekly,holiday_paid=holiday,overlap_confirmed=confirmed)
    def test_partial_hours_and_cap(self):
        for hours,amount in [(2,'200.00'),(4,'400.00'),(6,'600.00'),(8,'800.00'),(10,'800.00')]:
            with self.subTest(hours=hours):self.assertEqual(self.day(working_us=hours*3600000000,payable_us=hours*3600000000)['earnings'],amount)
    def test_full_day(self):self.assertEqual(self.day(state='FULL_DAY',payable_us=None)['earnings'],'800.00')
    def test_half_day(self):self.assertEqual(self.day(state='HALF_DAY',payable_us=None)['earnings'],'400.00')
    def test_leave(self):self.assertEqual(self.day(state='LEAVE')['earnings'],'0.00')
    def test_paid_weekly_off(self):self.assertEqual(self.day(state='ABSENT',weekly_off=True,policy=self.policy())['earnings'],'800.00')
    def test_unpaid_weekly_off(self):self.assertEqual(self.day(state='ABSENT',weekly_off=True,policy=self.policy(False))['earnings'],'0.00')
    def test_paid_holiday(self):self.assertEqual(self.day(state='ABSENT',holiday=True,policy=self.policy())['earnings'],'800.00')
    def test_unpaid_holiday(self):self.assertEqual(self.day(state='ABSENT',holiday=True,policy=self.policy(holiday=False))['earnings'],'0.00')
    def test_worked_weekly_off(self):self.assertEqual(self.day(weekly_off=True,policy=self.policy(),payable_us=3600000000)['earnings'],'100.00')
    def test_worked_holiday(self):self.assertEqual(self.day(holiday=True,policy=self.policy(),payable_us=3600000000)['earnings'],'100.00')
    def test_overlap_holiday_precedence(self):
        row=self.day(state='ABSENT',weekly_off=True,holiday=True,policy=self.policy(True,False));self.assertEqual(row['earnings'],'0.00');self.assertEqual(row['category'],'HOLIDAY')
    def test_overlap_requires_confirmation(self):self.assertTrue(self.day(state='ABSENT',weekly_off=True,holiday=True,policy=self.policy(confirmed=False))['issues'])
    def test_leave_off_remains_unpaid(self):self.assertEqual(self.day(state='LEAVE',weekly_off=True,holiday=True,policy=self.policy())['earnings'],'0.00')
    def test_missing_policy(self):self.assertIn('Payroll policy configuration required.',self.day(state='ABSENT',holiday=True)['issues'])
    def test_work_needs_no_unworked_policy(self):self.assertFalse(self.day(holiday=True,weekly_off=True)['issues'])
    def test_missing_rate(self):self.assertIn('Daily salary rate required',self.day(rate=None)['issues']);self.assertIsNone(self.day(rate=None)['earnings'])
    def test_zero_duration_not_paid_as_off(self):self.assertEqual(self.day(holiday=True,payable_us=0,working_us=0)['earnings'],'0.00')
    def test_negative_duration_rejected(self):
        with self.assertRaises(ValueError):self.day(payable_us=-1)
    def test_negative_rate_rejected(self):
        with self.assertRaises(ValueError):self.day(rate='-1')
    def test_open_unknown_future_block(self):
        for state in ('OPEN','UNCLASSIFIED','FUTURE'):
            with self.subTest(state=state):self.assertTrue(self.day(state=state)['issues']);self.assertIsNone(self.day(state=state)['earnings'])
    def test_round_half_up(self):self.assertEqual(money('1.005'),Decimal('1.01'));self.assertEqual(self.day(rate='1.01',payable_us=EIGHT_HOURS_US//2)['earnings'],'0.51')
    def test_paid_off_no_double_payment(self):self.assertEqual(self.day(state='ABSENT',holiday=True,weekly_off=True,policy=self.policy())['earnings'],'800.00')
