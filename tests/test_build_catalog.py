import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pdfplumber
from openpyxl import load_workbook

from build_catalog import build, parse_value, product_type_identity


class PipelineTests(unittest.TestCase):
    def test_product_type_provenance_uses_extracted_page(self):
        row = {"spec_type": "Identity", "attribute": "Device Type", "datasheet_value": "Developer Kit", "page_num": 2}
        self.assertEqual(product_type_identity([row]),
                         ("Developer Kit", 2, "Specifications: Device Type"))
        self.assertEqual(product_type_identity([]), (None, None, None))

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

    def test_unit_can_come_from_a_trailing_parenthetical_heading(self):
        for raw, attribute, expected in (
            ("102", "Memory Bandwidth (GB/s)", (102, None, None, "GB/s")),
            ("68–102", "Memory Bandwidth (GB/s)", (None, 68, 102, "GB/s")),
            ("25 W", "Power Envelope (V)", (25, None, None, "W")),
            ("4", "Digital I/O Channels (Total)", (4, None, None, None)),
            ("102", "Bandwidth (GB/s) nominal", (102, None, None, None)),
            ("25", "Power (mW)", (25, None, None, None)),
            ("25 mW", "Power (W)", (None, None, None, None)),
        ):
            with self.subTest(raw=raw, attribute=attribute):
                self.assertEqual(parse_value(raw, attribute), expected)

    def test_failed_extraction_preserves_existing_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "unexpected_layout.pdf").touch()
            output = root / "catalog.xlsx"
            output.write_bytes(b"previous catalog")
            with patch("build_catalog.read_datasheet", side_effect=ValueError("missing specification columns")):
                with self.assertRaisesRegex(ValueError, "missing specification columns"):
                    build(root, output)
            self.assertEqual(output.read_bytes(), b"previous catalog")

    @unittest.skipUnless(os.environ.get("CATALOG_TEST_PDF_DIR"), "set CATALOG_TEST_PDF_DIR for pack test")
    def test_saved_catalog_against_datasheet_pack(self):
        pdf_dir = Path(os.environ["CATALOG_TEST_PDF_DIR"])
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "catalog.xlsx"
            self.assertEqual(build(pdf_dir, output), (20, 25, 466))
            workbook = load_workbook(output, read_only=True)
            try:
                self.assertEqual(workbook.sheetnames, ["1_Products", "2_Specs"])
                product_headers = next(workbook["1_Products"].values)
                spec_headers = next(workbook["2_Specs"].values)
                numeric_start = spec_headers.index("numeric_val")
                self.assertEqual(spec_headers[numeric_start:numeric_start + 4],
                                 ("numeric_val", "unit", "min_val", "max_val"))
                self.assertTrue({"page_count", "overview_source_page", "overview_text"}.isdisjoint(product_headers))
                self.assertTrue({"mode_or_qualifier", "raw_value", "value_type", "applies_to", "option_status", "operating_mode"}.isdisjoint(spec_headers))
                products = list(records(workbook["1_Products"]))
                specs = list(records(workbook["2_Specs"]))
                self.assertTrue(all(product["page_1_overview"] for product in products))
                self.assertEqual(len({row["spec_id"] for row in specs}), 466)
                sources = {row["product_id"]: row for row in products}
                self.assertEqual(sum(product["product_type"] is not None for product in products), 15)
                self.assertEqual(sum(product["product_type"] == "Developer Kit" for product in products), 2)
                self.assertEqual(sum(", Super mode" in row["attribute"] for row in specs), 16)
                bandwidth = [row for row in specs if row["attribute"].startswith("Memory Bandwidth")]
                self.assertEqual(len(bandwidth), 17)
                self.assertTrue(all(row["unit"] == "GB/s" and row["numeric_val"] is not None for row in bandwidth))
                identity = {(row["product_id"], row["attribute"]): row for row in specs if row["spec_type"] == "Identity"}
                expected_pages = set()
                for product in products:
                    product_id = product["product_id"]
                    self.assertEqual(product["product_name_source_page"], 1)
                    maker = identity.get((product_id, "Manufacturer"))
                    if maker:
                        self.assertEqual((product["manufacturer"], product["manufacturer_source_page"],
                                          product["manufacturer_source"]),
                                         (maker["datasheet_value"], maker["page_num"], "Specifications: Manufacturer"))
                    else:
                        self.assertEqual((product["manufacturer"], product["manufacturer_source_page"],
                                          product["manufacturer_source"]), (None, None, None))
                    device = identity.get((product_id, "Device Type"))
                    actual_type = (product["product_type"], product["product_type_source_page"],
                                   product["product_type_source"])
                    if device:
                        self.assertEqual(actual_type, (device["datasheet_value"], device["page_num"], "Specifications: Device Type"))
                    else:
                        self.assertEqual(actual_type, (None, None, None))
                    filename = product["source_filename"]
                    with pdfplumber.open(pdf_dir / filename) as pdf:
                        expected_pages.update((filename, page.page_number) for page in pdf.pages)
                        if product["product_name"] in {"AIB-MN33-S1", "IGX Thor Developer Kit Mini", "EAC-2100"}:
                            first_page = " ".join(pdf.pages[0].extract_text().split())
                            expected_intro = first_page.split("Specifications", 1)[0]
                            self.assertEqual(expected_intro, f"{product['product_name']} {product['page_1_overview']} ")
                self.assertEqual({(row["source_filename"], row["page_num"]) for row in specs}, expected_pages)
                for row in specs:
                    self.assertEqual(row["source_filename"], sources[row["product_id"]]["source_filename"])

                def find(product, attribute):
                    matches = [row for row in specs if row["product_name"] == product and row["attribute"] == attribute]
                    self.assertEqual(len(matches), 1)
                    return matches[0]

                seeed_poe = find("reComputer Industrial J2012", "PoE")
                self.assertEqual((seeed_poe["datasheet_value"], seeed_poe["page_num"]), ("Yes", 1))
                self.assertIn("(PoE opt)", sources[seeed_poe["product_id"]]["page_1_overview"])
                thor_kit = "IGX Thor Developer Kit Mini"
                thor_size = find(thor_kit, "Dimensions")
                self.assertEqual((thor_size["datasheet_value"], thor_size["page_num"]),
                                 ("243.19 × 112.4 × 56.88 mm", 1))
                self.assertEqual(find(thor_kit, "Form Factor")["datasheet_value"], "699-pin B2B (100x87mm)")
                nano_kit = "Jetson Orin Nano Super Developer Kit"
                self.assertEqual(find(nano_kit, "Form Factor")["datasheet_value"], "260-pin SO-DIMM (69.6x45mm)")
                self.assertFalse(any(row["product_name"] == nano_kit and row["attribute"] == "Dimensions"
                                     for row in specs))
                nano = "Jetson Orin Nano 8GB"
                peak = find(nano, "Max AI Performance, Super mode (TOPS)")
                power = find(nano, "Power Envelope, Super mode")
                self.assertEqual((peak["datasheet_value"], peak["numeric_val"], peak["unit"]), ("67 TOPS", 67, "TOPS"))
                self.assertEqual((power["datasheet_value"], power["min_val"], power["max_val"], power["unit"]), ("7–25 W", 7, 25, "W"))
                unlabeled_power = find(nano, "Power Envelope")
                self.assertEqual((unlabeled_power["min_val"], unlabeled_power["max_val"], unlabeled_power["unit"]), (7, 15, "W"))
                self.assertIsNone(find("EAC-2100", "Ethernet Ports")["unit"])
                self.assertEqual(find("Blox - MX1010-1", "Compute Module Families")["page_num"], 2)
            finally:
                workbook.close()


def records(sheet):
    columns, *rows = sheet.values
    return (dict(zip(columns, row, strict=True)) for row in rows)
