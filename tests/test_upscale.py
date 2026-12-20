import argparse
import ctypes as C
import importlib.util
import sys
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "geforce_now_4k_upscale.py"
SPEC = importlib.util.spec_from_file_location("geforce_now_4k_upscale", MODULE_PATH)
upscale = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = upscale
SPEC.loader.exec_module(upscale)


class TitleTests(unittest.TestCase):
    def test_normalize_title(self):
        self.assertEqual(upscale.normalize_title("  GeForce   NOW "), "geforce now")

    def test_title_matches_case_insensitively(self):
        self.assertTrue(upscale.title_matches("NVIDIA GeForce NOW - Chrome", "geforce now"))

    def test_title_rejects_empty_query(self):
        self.assertFalse(upscale.title_matches("GeForce NOW", "  "))

    def test_title_rejects_different_window(self):
        self.assertFalse(upscale.title_matches("Terminal", "geforce now"))


class ArgumentTests(unittest.TestCase):
    def test_parse_decimal_window_id(self):
        self.assertEqual(upscale.parse_window_id("123"), 123)

    def test_parse_hexadecimal_window_id(self):
        self.assertEqual(upscale.parse_window_id("0x1a"), 26)

    def test_parse_invalid_window_id(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            upscale.parse_window_id("invalid")

    def test_parse_non_positive_window_id(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            upscale.parse_window_id("0")

    def test_positive_int_rejects_zero(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            upscale.positive_int("0")

    def test_positive_float_rejects_negative_value(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            upscale.positive_float("-1")

    def test_default_output_is_4k(self):
        args = upscale.build_parser().parse_args([])
        self.assertEqual(args.output_width, 3840)
        self.assertEqual(args.output_height, 2160)
        self.assertEqual(args.filter, "bilinear")
        self.assertFalse(args.no_composite)

    def test_no_composite_flag(self):
        args = upscale.build_parser().parse_args(["--no-composite"])
        self.assertTrue(args.no_composite)


class DepthTests(unittest.TestCase):
    def test_default_depth_is_supported(self):
        self.assertTrue(upscale.is_supported_depth(24, 24))

    def test_argb32_depth_is_supported(self):
        self.assertTrue(upscale.is_supported_depth(32, 24))

    def test_unsupported_depth_is_rejected(self):
        self.assertFalse(upscale.is_supported_depth(16, 24))


class TransformTests(unittest.TestCase):
    def test_downscale_by_two(self):
        transform = upscale.make_scale_transform(1920, 1080, 3840, 2160)
        self.assertEqual(transform.matrix[0][0], 32768)
        self.assertEqual(transform.matrix[1][1], 32768)
        self.assertEqual(transform.matrix[2][2], 65536)

    def test_upscale_by_two(self):
        transform = upscale.make_scale_transform(3840, 2160, 1920, 1080)
        self.assertEqual(transform.matrix[0][0], 131072)
        self.assertEqual(transform.matrix[1][1], 131072)

    def test_non_uniform_scale(self):
        transform = upscale.make_scale_transform(1000, 500, 2000, 1000)
        self.assertEqual(transform.matrix[0][0], 32768)
        self.assertEqual(transform.matrix[1][1], 32768)

    def test_transform_layout(self):
        self.assertEqual(C.sizeof(upscale.XTransform), 9 * C.sizeof(C.c_int32))

    def test_event_layout(self):
        self.assertEqual(C.sizeof(upscale.XEvent), 24 * C.sizeof(C.c_long))


if __name__ == "__main__":
    unittest.main()
