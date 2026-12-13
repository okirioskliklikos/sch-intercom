import unittest
from unittest.mock import patch

from tools.live_prompt import ask_yes_no


class LivePromptTests(unittest.TestCase):
    def test_both_layouts(self):
        for expected, answers in (("ναι", "y Y yes YES ν Ν ναι ΝΑΙ"),
                                  ("όχι", "n N no NO ο Ο όχι ΟΧΙ")):
            for answer in answers.split():
                with self.subTest(answer=answer), patch("builtins.input", return_value=f" {answer} ") as read:
                    self.assertEqual(ask_yes_no("OK?"), expected)
                    read.assert_called_once_with("OK? [y/n]: ")

    def test_retry(self):
        with patch("builtins.input", side_effect=["", "?", "n"]) as read, patch("builtins.print"):
            self.assertEqual(ask_yes_no("OK?"), "όχι")
            self.assertEqual(read.call_count, 3)

    def test_optional_unknown(self):
        with patch("builtins.input", side_effect=["?", ""]) as read, patch("builtins.print"):
            self.assertEqual(ask_yes_no("OK?", allow_unknown=True), "δεν ξέρω")
            self.assertEqual(read.call_count, 2)
