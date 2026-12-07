from pathlib import Path
import unittest

from streamlit.testing.v1 import AppTest

from test_analysis import HEADER, ROWS, csv_bytes


APP = Path(__file__).resolve().parents[1] / "app.py"


def widget_key(app, name):
    return f"analysis_{app.session_state['upload_id']}_{name}"


class DashboardTests(unittest.TestCase):
    def test_upload_filters_and_session_reset(self):
        app = AppTest.from_file(APP, default_timeout=15).run()
        second = AppTest.from_file(APP, default_timeout=15).run()
        self.assertIn("Upload an orders CSV", app.info[0].value)

        app.file_uploader[0].set_value(("different_name.csv", csv_bytes(ROWS), "text/csv")).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.metric[2].value, "−₹30.00")
        self.assertIn("Beta (category)", " ".join(item.value for item in app.markdown))
        self.assertIn("Upload an orders CSV", second.info[0].value)

        app.multiselect(key=widget_key(app, "filter_Category")).set_value(["Alpha"]).run()
        self.assertEqual(app.metric[2].value, "₹40.00")
        app.multiselect(key=widget_key(app, "filter_City")).set_value(["Elm"]).run()
        self.assertIn("No orders match these filters", app.warning[0].value)

        changed = (ROWS[0], (ROWS[1][0], ROWS[1][1], "Delta", *ROWS[1][3:]))
        app.file_uploader[0].set_value(("revised.csv", csv_bytes(changed), "text/csv")).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.multiselect(key=widget_key(app, "filter_Category")).value, [])
        self.assertEqual(app.metric[2].value, "−₹70.00")
        self.assertIn("Delta (category)", " ".join(item.value for item in app.markdown))

        bad_header = tuple(column for column in HEADER if column != "Units")
        app.file_uploader[0].set_value(("invalid.csv", csv_bytes([], bad_header), "text/csv")).run()
        self.assertIn("Missing required columns: Units", app.error[0].value)
        self.assertFalse(app.metric)
        app.file_uploader[0].clear().run()
        self.assertIn("Upload an orders CSV", app.info[0].value)
        self.assertFalse(app.metric)

    def test_scenarios_and_goals(self):
        app = AppTest.from_file(APP, default_timeout=15).run()
        app.file_uploader[0].set_value(("scenario.csv", csv_bytes(ROWS), "text/csv")).run()
        comparison = app.table[0].value
        self.assertEqual(comparison["Historical"].tolist(), comparison["Scenario"].tolist())
        app.slider(key=widget_key(app, "lever_0")).set_value(100).run()
        self.assertEqual(app.table[0].value.loc["Contribution profit", "Scenario"], "₹10.00")
        app.number_input(key=widget_key(app, "profit_target")).set_value(100_000.0).run()
        self.assertIn("unattainable within these caps", app.warning[0].value)
        app.number_input(key=widget_key(app, "profit_target")).set_value(0.0).run()
        self.assertIn("meets the target", app.success[0].value)
        app.radio(key=widget_key(app, "goal_metric")).set_value("Contribution margin").run()
        margin_key = widget_key(app, "margin_target")
        app.number_input(key=margin_key).set_value(101.0).run()
        self.assertLessEqual(app.number_input(key=margin_key).value, 100.0)


if __name__ == "__main__":
    unittest.main()
