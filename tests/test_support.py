from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import unittest


def require_tk(test_case: "unittest.TestCase"):
    try:
        import tkinter
    except ImportError as error:
        test_case.skipTest(f"Tkinter unavailable: {error}")
    return tkinter
