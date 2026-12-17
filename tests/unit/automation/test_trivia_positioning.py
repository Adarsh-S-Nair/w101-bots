"""Question positioning follows Chrome controls even when the page reflows."""
from dataclasses import replace
import unittest

from src.utils.trivia_reader import Node, ReadError, check_selection, match_question


class TestTriviaPositioning(unittest.TestCase):
    def layout(self, x, y, first_height):
        children = [Node("Text", "which city?", (x, y, x+600, y+70), True)]
        for i, name in enumerate(("austin", "boston", "tampa", "london")):
            left = x + 280 * (i % 2)
            top = y + 80 + first_height * (i // 2)
            children.extend([
                Node("Hyperlink", "", (left, top, left+24, top+30), True, "largecheckbox"),
                Node("Text", name, (left+35, top, left+220, top+23), True)
            ])
        children.append(Node("Button", "next question!", (x, y+240, x+120, y+280), True))
        return children

    def test_wrapping_and_window_movement_use_actual_checkbox_centers(self):
        for x, y, row in ((0, 0, 40), (333, 154, 80), (-1050, 220, 95)):
            nodes = self.layout(x, y, row)
            for i, label in enumerate(nodes[2:9:2]):
                with self.subTest(x=x, row=row, option=i):
                    question = match_question(nodes, {"which city?": label.name}, None, 1)
                    self.assertEqual(question.target, (x+280*(i%2)+12, y+80+row*(i//2)+15))

    def test_reflow_after_selection_blocks_submission(self):
        nodes = self.layout(200, 120, 45)
        question = match_question(nodes, {"which city?": "tampa"}, None, 2)
        shifted = self.layout(200, 120, 80)
        shifted[5] = replace(shifted[5], classes="largecheckboxselected")
        with self.assertRaises(ReadError):
            check_selection(shifted, question, *shifted[-1].center)

    def test_label_unrelated_to_nearest_checkbox_is_rejected(self):
        nodes = self.layout(250, 50, 40)
        nodes[2], nodes[8] = nodes[8], nodes[2]
        with self.assertRaises(ReadError):
            match_question(nodes, {"which city?": "london"}, None, 1)
