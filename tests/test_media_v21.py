import unittest
from darkshorts import media


class OCRClassificationTests(unittest.TestCase):
    def test_atordoamento_is_knock_not_elimination(self):
        result = media._classify_ocr_text("ATORDOAMENTO! jogador", 0.91)
        self.assertEqual(result["detected_event_type"], "knock")
        self.assertTrue(result["knock_evidence"])
        self.assertFalse(result["elimination_evidence"])

    def test_eliminacao_is_elimination(self):
        result = media._classify_ocr_text("ELIMINAÇÃO! jogador", 0.88)
        self.assertEqual(result["detected_event_type"], "elimination")
        self.assertTrue(result["elimination_evidence"])
        self.assertFalse(result["knock_evidence"])

    def test_low_confidence_does_not_create_event(self):
        result = media._classify_ocr_text("ELIMINAÇÃO", 0.25)
        self.assertIsNone(result["detected_event_type"])
        self.assertFalse(result["elimination_evidence"])

    def test_knock_then_elimination_correlates_within_window(self):
        events = [
            {"timestamp_seconds": 10.0, "event_type": "knock", "region": "bottom_center_notification", "text": "ATORDOAMENTO"},
            {"timestamp_seconds": 15.5, "event_type": "elimination", "region": "bottom_center_notification", "text": "ELIMINAÇÃO"},
        ]
        result = media._correlate_event_timeline(events)
        self.assertTrue(result[0]["followed_by_elimination_within_12s"])
        self.assertEqual(result[0]["correlated_elimination_timestamp_seconds"], 15.5)

    def test_knock_without_later_elimination_is_not_promoted(self):
        events = [{"timestamp_seconds": 10.0, "event_type": "knock", "region": "bottom_center_notification", "text": "ATORDOAMENTO"}]
        result = media._correlate_event_timeline(events)
        self.assertFalse(result[0]["followed_by_elimination_within_12s"])

    def test_elimination_beyond_window_is_not_correlated(self):
        events = [
            {"timestamp_seconds": 10.0, "event_type": "knock", "region": "bottom_center_notification", "text": "ATORDOAMENTO"},
            {"timestamp_seconds": 23.0, "event_type": "elimination", "region": "bottom_center_notification", "text": "ELIMINAÇÃO"},
        ]
        result = media._correlate_event_timeline(events)
        self.assertFalse(result[0]["followed_by_elimination_within_12s"])


if __name__ == "__main__":
    unittest.main()
