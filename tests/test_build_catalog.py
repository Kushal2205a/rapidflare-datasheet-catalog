import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook

from build_catalog import build, parse_value


class PipelineTests(unittest.TestCase):
    def test_numeric_parser_preserves_bounds_and_ignores_compound_text(self):
        for raw, expected in (
            ("164 g", (164, None, None, "g")),
            ("2,048", (2048, None, None, None)),
            ("0", (0, None, None, None)),
            ("7–25 W", (None, 7, 25, "W")),
            ("-25--10 °C", (None, -25, -10, "°C")),
            ("95% @ 40°C (non-condensing)", (None, None, None, None)),
            ("10 G, IEC 60068-2-27, half sine, 11 ms", (None, None, None, None)),
            ("802.3af", (None, None, None, None)),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(parse_value(raw), expected)

    def test_changed_override_fails_without_replacing_existing_output(self):
        filename = "Seeed_Studio_reComputer_Industrial_J2012_datasheet.pdf"
        for raw, evidence, error in (
            ("No", "2x RJ45 (PoE opt)", "expected one matching row"),
            ("Yes", "2x RJ45", "expected evidence changed or missing"),
        ):
            with self.subTest(raw=raw, evidence=evidence), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / filename).touch()
                output = root / "catalog.xlsx"
                output.write_bytes(b"previous catalog")
                row = {"spec_id": "seeed:p1:r1", "source_filename": filename, "page_num": 1,
                       "attribute": "PoE", "raw_value": raw}
                extracted = (("seeed",), [row], {1: evidence})
                with patch("build_catalog.read_datasheet", return_value=extracted):
                    with self.assertRaisesRegex(ValueError, error):
                        build(root, output)
                self.assertEqual(output.read_bytes(), b"previous catalog")

    @unittest.skipUnless(os.environ.get("CATALOG_TEST_PDF_DIR"), "set CATALOG_TEST_PDF_DIR for pack test")
    def test_saved_catalog_against_datasheet_pack(self):
        pdf_dir = Path(os.environ["CATALOG_TEST_PDF_DIR"])
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "catalog.xlsx"
            self.assertEqual(build(pdf_dir, output), (20, 25, 466, 5))
            workbook = load_workbook(output, read_only=True)
            try:
                self.assertEqual(workbook.sheetnames, ["1_Products", "2_Specs", "3_Comparison_Rules"])
                products = list(records(workbook["1_Products"]))
                specs = list(records(workbook["2_Specs"]))
                self.assertTrue(all(product["overview_text"] for product in products))
                self.assertEqual(len({row["spec_id"] for row in specs}), 466)
                sources = {row["product_id"]: row for row in products}
                expected_pages = set()
                for product in products:
                    expected_pages.update((product["source_filename"], p) for p in range(1, product["page_count"] + 1))
                self.assertEqual({(row["source_filename"], row["page_num"]) for row in specs}, expected_pages)
                for row in specs:
                    self.assertEqual(row["source_filename"], sources[row["product_id"]]["source_filename"])

                def find(product, attribute):
                    matches = [row for row in specs if row["product_name"] == product and row["attribute"] == attribute]
                    self.assertEqual(len(matches), 1)
                    return matches[0]

                for attribute, raw in (("PoE", "Yes"), ("PoE Port Count", "1"), ("PoE Standard", "802.3af")):
                    row = find("reComputer Industrial J2012", attribute)
                    self.assertEqual((row["raw_value"], row["option_status"], row["page_num"]), (raw, "Optional", 1))
                for attribute, scope in (("Dimensions", "kit"), ("Form Factor", "module")):
                    self.assertEqual(find("IGX Thor Developer Kit Mini", attribute)["applies_to"], scope)
                nano = "Jetson Orin Nano 8GB"
                peak = find(nano, "Max AI Performance, Super mode (TOPS)")
                power = find(nano, "Power Envelope, Super mode")
                self.assertEqual((peak["mode_or_qualifier"], peak["numeric_val"]), ("Super mode", 67))
                self.assertEqual((power["mode_or_qualifier"], power["min_val"], power["max_val"]), ("Super mode", 7, 25))
                self.assertIsNone(find(nano, "Power Envelope")["mode_or_qualifier"])
                self.assertEqual(find("Blox - MX1010-1", "Compute Module Families")["page_num"], 2)
            finally:
                workbook.close()


def records(sheet):
    columns, *rows = sheet.values
    return (dict(zip(columns, row, strict=True)) for row in rows)
