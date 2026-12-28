"""On GitHub every failed test also becomes an annotation: its name and the last lines of what went wrong.  Annotations stand on the page of the run, where everybody can read them;
the log itself is only shown to people who are signed in.  "python -m unittest discover" loads this module with the others, and that is all it takes.
Run: python -m unittest tests.test_failures_on_github -v"""
import io
import os
import sys
import unittest

MOST = 10                                  # GitHub shows no more of one step


def _quoted(text, more=()):
    """GitHub's own rules: a line break would end the message, and in the title ":" and "," would end the title."""
    for char in ('%', '\r', '\n', *more):
        text = text.replace(char, f'%{ord(char):02X}')
    return text


def annotation(kind, name, text):
    last = [line for line in text.rstrip().splitlines() if line.strip()][-12:]
    return f"::error title={_quoted(f'{kind} {name}', ':,')}::{_quoted(chr(10).join(last)[-1500:])}"


def with_annotations(print_errors):
    def printErrors(self):
        print_errors(self)
        failed = [('ERROR', *e) for e in self.errors] + [('FAIL', *e) for e in self.failures]
        for kind, test, text in failed[:MOST]:
            print(annotation(kind, test.id(), text), flush=True)
    return printErrors


if os.environ.get('GITHUB_ACTIONS') == 'true':
    unittest.TextTestResult.printErrors = with_annotations(unittest.TextTestResult.printErrors)


class Annotations(unittest.TestCase):
    def test_one_line_that_github_understands(self):
        line = annotation('FAIL', "test_a (x.Y) (kind='HTTP, 100%')", 'Traceback:\n  File "a.py", line 1\n\nAssertionError: 0 is not 1: why\n')
        self.assertEqual(line, "::error title=FAIL test_a (x.Y) (kind='HTTP%2C 100%25')::Traceback:%0A  File \"a.py\", line 1%0AAssertionError: 0 is not 1: why")
        self.assertEqual(annotation('ERROR', 'a:b', '\n'.join(map(str, range(40)))).count('%0A'), 11, 'the last lines are enough')
        self.assertLess(len(annotation('ERROR', 'a', 'x' * 100_000)), 1600)

    def test_failures_errors_and_parts_of_a_test_are_named(self):
        class Bad(unittest.TestCase):
            def test_error(self):
                raise ValueError('no: way')

            def test_parts(self):
                for n in range(3):
                    with self.subTest(n=n):
                        self.assertNotEqual(n, 1)

            def test_good(self):
                pass

        class Result(unittest.TextTestResult):
            printErrors = with_annotations(lambda self: None)
        shown, out = io.StringIO(), sys.stdout
        sys.stdout = shown
        try:
            unittest.TextTestRunner(stream=io.StringIO(), resultclass=Result).run(unittest.defaultTestLoader.loadTestsFromTestCase(Bad))
        finally:
            sys.stdout = out
        lines = shown.getvalue().splitlines()
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(lines[0].startswith('::error title=ERROR ') and 'test_error' in lines[0] and lines[0].endswith('ValueError: no: way'), lines[0])
        self.assertTrue(lines[1].startswith('::error title=FAIL ') and 'test_parts' in lines[1] and '(n=1)' in lines[1], lines[1])


if __name__ == '__main__':
    unittest.main()
