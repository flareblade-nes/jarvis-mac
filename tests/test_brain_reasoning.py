import unittest
from unittest.mock import patch

from jarvis.brain import JarvisBrain


class ReasoningTests(unittest.TestCase):
    @patch("jarvis.brain.load_config", return_value={"answer_style": "concise"})
    def test_reasoning_effort(self, _config):
        preset = {"reasoning_effort": "medium"}
        self.assertEqual(JarvisBrain._reasoning_effort("Hello", preset), "medium")
        self.assertEqual(JarvisBrain._reasoning_effort("Analyze these results", preset), "high")
        self.assertEqual(JarvisBrain._reasoning_effort("Quick answer: analyze this", preset), "low")
        self.assertIsNone(JarvisBrain._reasoning_effort("Analyze this", {}))

    @patch.object(JarvisBrain, "_load_personal_memory", return_value=[])
    @patch("jarvis.brain.Path.read_text", side_effect=FileNotFoundError)
    def test_prompt_includes_completion_guidance(self, _read, _memory):
        prompt = JarvisBrain._system_prompt({"assistant_persona": "irl"}, "Alex")
        self.assertIn("check that it addresses every part", prompt)
        self.assertIn("specific limitation", prompt)
        self.assertIn("Separate observed results from assumptions", prompt)


if __name__ == "__main__":
    unittest.main()
