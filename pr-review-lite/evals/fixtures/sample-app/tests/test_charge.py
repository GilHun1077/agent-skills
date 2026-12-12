import unittest

from payments.charge import charge_status


class ChargeTests(unittest.TestCase):
    def test_boundaries(self):
        self.assertEqual(charge_status(0), "invalid_amount")
        self.assertEqual(charge_status(99), "below_minimum")
        self.assertEqual(charge_status(100), "accepted")
        self.assertEqual(charge_status(101), "accepted")


if __name__ == "__main__":
    unittest.main()
