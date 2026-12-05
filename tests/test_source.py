import ast
import unittest

from parse_py3 import absolute_module, parse


class SourceTests(unittest.TestCase):
    def test_unicode_crlf_spans_and_nested_imports(self):
        source = (
            "é = 1; import math as m\r\nif False:\r\n    from .helpers import run\r\n"
        )
        result = parse(source)
        self.assertIsInstance(result.tree, ast.Module)
        self.assertEqual(len(result.imports), 2)
        first, second = result.imports
        self.assertEqual(first.span.start.byte_column, 8)
        self.assertEqual((first.names[0].name, first.names[0].asname), ("math", "m"))
        self.assertEqual(absolute_module(second, package="toolkit"), "toolkit.helpers")
        self.assertIn("\r\n", [item.text for item in result.tokens])

    def test_encoding_and_syntax_distinctions(self):
        result = parse(b"# coding: latin-1\nname = '\xe9'\n")
        self.assertIn("'é'", result.source)
        self.assertEqual(parse(b"# coding: missing\n").diagnostics[0].code, "PY002")
        self.assertIsNotNone(parse("return 1").tree)
        self.assertEqual(
            parse("return 1", check_compile=True).diagnostics[0].code, "PY001"
        )

    def test_static_inspection_does_not_execute_source(self):
        result = parse("raise RuntimeError('unused')\nfrom .. import feature\n")
        self.assertEqual(
            absolute_module(result.imports[0], package="app.plugins"), "app"
        )
        self.assertFalse(result.diagnostics)
