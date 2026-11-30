import unittest

from airbridge.status_web import render_page


class StatusPageTests(unittest.TestCase):
    def test_status_values_are_escaped_and_page_refreshes(self):
        page = render_page([("ASIAIR", "<unknown>")], "2026-11-30 19:00:00").decode()
        self.assertIn("2026-11-30 19:00:00 UTC", page)
        self.assertIn("&lt;unknown&gt;", page)
        self.assertNotIn("<unknown>", page)
        self.assertIn('http-equiv="refresh" content="15"', page)
