import unittest
from io import StringIO
import csv

from analysis import Economics, filter_orders, read_orders, seek_goal, segments


HEADER = (
    "Order_ID", "Order_Date", "Category", "City", "Units", "Gross_Sales_INR", "Net_Sales_INR",
    "Unit_Cost_INR", "Delivery_Cost_INR", "Return_Handling_Cost_INR", "Returned",
    "Customer_Rating", "Promised_Delivery_Hours", "Actual_Delivery_Hours",
)
ROWS = (
    ("A", "2025-03-01", "Alpha", "Cedar", 1, 100, 80, 30, 10, 0, "No", 4, 24, 12),
    ("B", "2025-03-02", "Beta", "Elm", 2, 200, 150, 40, 20, 10, "Yes", "", 24, 30),
    ("C", "2025-03-02", "Gamma", "Elm", 1, 120, 100, 50, 10, 0, "0", 5, 24, 24),
)


def csv_bytes(rows, header=HEADER):
    stream = StringIO()
    writer = csv.writer(stream)
    writer.writerow(header)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


class ProfitabilityTests(unittest.TestCase):
    def setUp(self):
        self.data, self.notes = read_orders(csv_bytes(ROWS))
        self.economy = Economics.from_orders(self.data)
        self.baseline = self.economy.estimate()

    def test_reconciliation(self):
        self.assertFalse(self.notes)
        self.assertEqual(self.economy.gross, 420)
        self.assertEqual(self.economy.booked, 330)
        self.assertEqual(self.baseline["revenue"], 180)
        self.assertEqual(self.baseline["profit"], -30)
        self.assertAlmostEqual(self.baseline["margin"], -30 / 180)
        self.assertAlmostEqual(self.baseline["return_rate"], 1 / 3)
        self.assertAlmostEqual(self.data["on_time"].mean(), 2 / 3)
        self.assertEqual(self.data["rating"].mean(), 4.5)
        self.assertEqual(self.economy.estimate(0, 0, 0), self.baseline)

    def test_filter_and_segment_totals(self):
        subset = filter_orders(self.data, {"City": ["Elm"]}, "2025-03-02", "2025-03-02")
        self.assertEqual(len(subset), 2)
        self.assertEqual(Economics.from_orders(subset).estimate()["profit"], -70)
        self.assertTrue(filter_orders(self.data, {"City": ["Elm"], "Category": ["Alpha"]}).empty)
        table = segments(self.data, "Category")
        self.assertEqual(table["profit"].sum(), self.baseline["profit"])
        self.assertEqual(table.index[0], "Beta")

    def test_scenario_accounts_for_overlap(self):
        result = self.economy.estimate(0.2, 0.5, 0.25)
        self.assertEqual(result["revenue"], 268)
        self.assertEqual(result["delivery"], 30)
        self.assertEqual(result["handling"], 5)
        self.assertEqual(result["profit"], 73)
        self.assertEqual(result["returns"], 0.5)
        with self.assertRaisesRegex(ValueError, "between 0% and 100%"):
            self.economy.estimate(return_prevention=1.1)

    def test_goal_proof_and_search(self):
        limits = (0.2, 0.5, 0.25)
        status, plan, ceiling = seek_goal(self.economy, "profit", 50, limits)
        self.assertEqual(status, "found")
        self.assertEqual(ceiling, 73)
        self.assertGreaterEqual(self.economy.estimate(*plan)["profit"], 50)
        self.assertTrue(all(change <= cap for change, cap in zip(plan, limits)))
        status, plan, _ = seek_goal(self.economy, "margin", 0.1, limits)
        self.assertEqual(status, "found")
        self.assertGreaterEqual(self.economy.estimate(*plan)["margin"], 0.1)
        self.assertEqual(seek_goal(self.economy, "profit", -30, limits)[0], "baseline")
        self.assertEqual(seek_goal(self.economy, "profit", 74, limits)[0], "unattainable")
        with self.assertRaisesRegex(ValueError, "cannot exceed 100%"):
            seek_goal(self.economy, "margin", 1.01, limits)
        with self.assertRaisesRegex(ValueError, "finite target"):
            seek_goal(self.economy, "profit", float("nan"), limits)
        all_returns = Economics.from_orders(self.data.loc[self.data["returned"]])
        self.assertEqual(seek_goal(all_returns, "margin", 0, (0, 0, 0))[0], "unattainable")
        self.assertEqual(seek_goal(all_returns, "margin", 0, (0, 1, 0))[0], "found")

    def test_data_validation_and_cleaning(self):
        with self.assertRaisesRegex(ValueError, "Missing required columns: Units"):
            read_orders(csv_bytes([], tuple(name for name in HEADER if name != "Units")))
        with self.assertRaisesRegex(ValueError, "wrong number of fields"):
            read_orders(csv_bytes([ROWS[0][:-1]]))
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            read_orders(b"\xffCSV")
        with self.assertRaisesRegex(ValueError, "contains no orders"):
            read_orders(csv_bytes([]))
        with self.assertRaisesRegex(ValueError, "conflicting rows"):
            read_orders(csv_bytes([ROWS[0], (ROWS[0][0], *ROWS[1][1:])]))
        data, notes = read_orders(csv_bytes([*ROWS, ROWS[0]]))
        self.assertEqual(len(data), len(ROWS))
        self.assertEqual(notes, ["Removed 1 identical rows."])


if __name__ == "__main__":
    unittest.main()
