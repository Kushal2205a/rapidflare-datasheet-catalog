import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pdfplumber
from openpyxl import load_workbook

from build_catalog import annotate_component_scope, annotate_optional_poe, build, parse_value, product_type_identity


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

    def test_optional_poe_pattern_is_independent_of_filename(self):
        for overview, presence, duplicate, expected in (
            ("Two RJ45 ports (PoE opt)", "Yes", False, 3),
            ("Two RJ45 ports (PoE optional)", "Yes", False, 3),
            ("Industrial gateway, optional PoE, IP40", "Yes", False, 3),
            ("Two PoE ports and optional Wi-Fi", "Yes", False, 0),
            ("802.3at PoE+, with optional mounting hardware", "Yes", False, 0),
            ("Two RJ45 ports (PoE opt)", "No", False, 0),
            ("Two RJ45 ports (PoE opt)", "Yes", True, 0),
        ):
            with self.subTest(overview=overview, presence=presence, duplicate=duplicate):
                rows = [
                    {"spec_type": spec_type, "attribute": attr, "datasheet_value": value, "option_status": None}
                    for spec_type, attr, value in (("I/O", "PoE", presence), ("I/O", "PoE Port Count", "1"),
                                                   ("Power", "PoE Standard", "802.3af"), ("I/O", "Ethernet Ports", "2"))
                ]
                if duplicate:
                    rows.append(dict(rows[0]))
                self.assertEqual(annotate_optional_poe(overview, rows), expected)
                self.assertIsNone(rows[3]["option_status"])
                self.assertEqual(sum(row["option_status"] == "Optional" for row in rows), expected)
                self.assertEqual(rows[0]["datasheet_value"], presence)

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

    def test_component_scope_requires_corroborating_evidence(self):
        for family, overview, expected_form, expected_size in (
            ("Family A", "Reference carrier for modules. 100 x 90 x 30 mm "
             "(height includes feet, carrier board and module).", "module", "kit"),
            ("Family B", "Reference carrier for modules. 100 x 90 x 29 mm "
             "(height includes carrier board and module).", None, None),
            ("Family A", "100 x 90 x 30 mm.", None, None),
        ):
            with self.subTest(family=family, overview=overview):
                kit_rows = scope_rows(family)
                annotate_component_scope([
                    (("kit", "Test Kit", "Test", "Developer Kit", overview), kit_rows, 1),
                    (("mod", "Test Module", "Test", "System-on-Module", ""), scope_rows("Family A"), 1),
                ])
                self.assertEqual(kit_rows[0]["applies_to"], expected_form)
                self.assertEqual(kit_rows[1]["applies_to"], expected_size)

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
            self.assertEqual(build(pdf_dir, output), (20, 25, 466, 3, 3))
            workbook = load_workbook(output, read_only=True)
            try:
                self.assertEqual(workbook.sheetnames, ["1_Products", "2_Specs"])
                product_headers = next(workbook["1_Products"].values)
                spec_headers = next(workbook["2_Specs"].values)
                self.assertTrue({"page_count", "overview_source_page", "overview_text"}.isdisjoint(product_headers))
                self.assertTrue({"mode_or_qualifier", "raw_value", "value_type"}.isdisjoint(spec_headers))
                products = list(records(workbook["1_Products"]))
                specs = list(records(workbook["2_Specs"]))
                self.assertTrue(all(product["page_1_overview"] for product in products))
                self.assertEqual(len({row["spec_id"] for row in specs}), 466)
                sources = {row["product_id"]: row for row in products}
                self.assertEqual(sum(product["product_type"] is not None for product in products), 15)
                self.assertEqual(sum(product["product_type"] == "Developer Kit" for product in products), 2)
                self.assertEqual(sum(row["operating_mode"] == "Super mode" for row in specs), 16)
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
                        self.assertTrue(product["source_filename"].startswith("NVIDIA_"))
                        self.assertEqual((product["manufacturer"], product["manufacturer_source_page"],
                                          product["manufacturer_source"]), ("NVIDIA", None, "Filename prefix"))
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

                optional_rows = {
                    (row["product_name"], row["page_num"], row["attribute"], row["datasheet_value"], row["option_status"])
                    for row in specs if row["option_status"]
                }
                self.assertEqual(optional_rows, {
                    ("reComputer Industrial J2012", 1, "PoE", "Yes", "Optional"),
                    ("reComputer Industrial J2012", 1, "PoE Port Count", "1", "Optional"),
                    ("reComputer Industrial J2012", 1, "PoE Standard", "802.3af", "Optional"),
                })
                for attribute, scope in (("Dimensions", "kit"), ("Form Factor", "module")):
                    self.assertEqual(find("IGX Thor Developer Kit Mini", attribute)["applies_to"], scope)
                nano_kit_form = find("Jetson Orin Nano Super Developer Kit", "Form Factor")
                self.assertEqual((nano_kit_form["datasheet_value"], nano_kit_form["applies_to"], nano_kit_form["page_num"]),
                                 ("260-pin SO-DIMM (69.6x45mm)", "module", 1))
                nano = "Jetson Orin Nano 8GB"
                peak = find(nano, "Max AI Performance, Super mode (TOPS)")
                power = find(nano, "Power Envelope, Super mode")
                self.assertEqual((peak["operating_mode"], peak["numeric_val"]), ("Super mode", 67))
                self.assertEqual((power["operating_mode"], power["min_val"], power["max_val"]), ("Super mode", 7, 25))
                self.assertIsNone(find(nano, "Power Envelope")["operating_mode"])
                self.assertIsNone(find("EAC-2100", "Ethernet Ports")["unit"])
                self.assertEqual(find("Blox - MX1010-1", "Compute Module Families")["page_num"], 2)
            finally:
                workbook.close()


def records(sheet):
    columns, *rows = sheet.values
    return (dict(zip(columns, row, strict=True)) for row in rows)


def scope_rows(family):
    return [
        {"spec_type": kind, "attribute": attr, "datasheet_value": value, "applies_to": None}
        for kind, attr, value in (
            ("Mechanical", "Form Factor", "699-pin B2B (100x87mm)"),
            ("Mechanical", "Dimensions", "100 × 90 × 30 mm"),
            ("Compatibility", "Compute Platforms", "Test platform"),
            ("Compatibility", "Compute Module Families", family),
        )
    ]
