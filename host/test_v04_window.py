"""Golden source positions; repeated tokens prevent absence-by-substring tests."""
import unittest

from build_job import build_prefix


def turn(label, *rows):
    return dict(speaker=label, start=rows[0][1], end=rows[-1][2], words=list(rows),
                text='WHOLE-TURN-SPOILER', inferred=True)


class Window(unittest.TestCase):
    def setUp(self):
        self.turns = [turn('3', ('before',1,2,True)),
                      turn(None, ('repeat',9.999,10.001,True), ('repeat',10,10.5,False),
                           ('!',10.001,10.7,False), ('too-long',11,20.001,True)),
                      turn('c2:1', ('below',15,19.999,False), ('above',16,20.001,False),
                           ('end',19,20,True), ('tied',20,20,False)),
                      turn('0', ('later',21,22,False))]

    def prefix(self, **kwargs):
        args = dict(mark_start_s=19, cutoff_s=20, window_start_s=10, window_end_s=25,
                    D=25, speaker='c2:1', marked_words='end')
        return build_prefix(self.turns, **(args | kwargs))

    def test_two_cuts_different_turns(self):
        # Expected (1,1),(1,2),(2,0),(2,2); final tied endpoint excluded by index.
        self.assertEqual(self.prefix(), ('Window starts at 00:10; earlier audio omitted.\n'
                         '[00:10] «–»: repeat !\n[00:15] «c2:1*»: below end', 2))

    def test_same_turn(self):
        self.assertEqual(self.prefix(window_start_s=15.001),
                         ('Window starts at 00:15; earlier audio omitted.\n[00:19] «c2:1*»: end', 2))

    def test_zero_start(self):
        self.assertEqual(self.prefix(window_start_s=0), ('[00:01] «3*»: before\n'
                         '[00:09] «–*»: repeat repeat !\n[00:15] «c2:1*»: below end', 2))

    def test_bad_selection(self):
        for bad in [dict(window_start_s=-1), dict(window_start_s=19.001), dict(window_end_s=19.999),
                    dict(window_end_s=26),dict(D=float('nan')),dict(window_start_s=True),
                    dict(cutoff_s=float('inf')),dict(mark_start_s=20.01),dict(mark_start_s=18.999),
                    dict(cutoff_s=19.999),dict(speaker='1'),dict(speaker=None),dict(marked_words=''),
                    dict(marked_words='END'),dict(mark_start_s=15,marked_words='below above end'),
                    dict(mark_start_s=10,speaker=None,cutoff_s=10.5,marked_words='repeat'),
                    dict(mark_start_s=15,cutoff_s=22,marked_words='below above end tied later'),
                    dict(window_start_s=20.5, mark_start_s=20.6,cutoff_s=20.9)]:
            with self.subTest(bad=bad), self.assertRaises(ValueError): self.prefix(**bad)

    def test_ambiguous_span(self):
        self.turns[2] = turn('c2:1', ('end',19,20,False), ('end',19,20,True))
        with self.assertRaises(ValueError): self.prefix()

    def test_malformed_source(self):
        for row in [('x',0,2,False), ('x',10,9,False), ('x',10,11), ('x',10,11,1),
                    ('x',float('nan'),11,False), ('x',True,11,False), ('x',10,float('inf'),False)]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.turns[1]['words'][1]=row
                self.prefix()
