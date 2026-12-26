"""Extract the supplied datasheet layout into a three-sheet Excel catalog."""

import argparse
import csv
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

import pdfplumber
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo


ROOT = Path(__file__).resolve().parent
PDF_HEADER = ["Spec type", "Attribute", "Value"]
PRODUCT_COLUMNS = (
    "product_id", "product_name", "manufacturer", "product_type", "overview_text",
    "source_filename", "page_count",
)
SPEC_COLUMNS = (
    "spec_id", "product_id", "product_name", "spec_type", "attribute", "mode_or_qualifier",
    "raw_value", "numeric_val", "min_val", "max_val", "unit", "source_filename", "page_num",
    "option_status", "applies_to",
)
RULE_COLUMNS = ("topic", "rule_description", "affected_products", "audit_ids")
NUMBER = r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
UNIT = r"GB/s|TFLOPS|GFLOPS|TOPS|GbE|MHz|GHz|VDC|°C|GB|W|V|kg|g|mm|%"
SIMPLE_VALUE = re.compile(
    rf"(?P<low>{NUMBER})(?:\s*[–—~\-]\s*(?P<high>{NUMBER}))?\s*(?P<unit>{UNIT})?"
)
MODE = re.compile(r",\s*(Super mode)(?=\s*(?:\(|$))", re.IGNORECASE)


def clean(text):
    """Join PDF layout whitespace while keeping the source words and symbols."""
    return " ".join(text.split()) if text else ""


def parse_value(raw):
    match = SIMPLE_VALUE.fullmatch(raw)
    if not match:
        return None, None, None, None
    low, high, unit = match.groups()
    low = parse_number(low)
    if high is None:
        return low, None, None, unit
    high = parse_number(high)
    return (None, low, high, unit) if low <= high else (None, None, None, None)


def parse_number(text):
    digits = text.replace(",", "")
    return float(digits) if "." in digits else int(digits)


def read_datasheet(path):
    specs = []
    page_text = {}
    product_id = path.stem.removesuffix("_datasheet")
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            number = page.page_number
            tables = page.find_tables()
            if len(tables) != 1:
                raise ValueError(f"{path.name}, page {number}: expected one specification table")
            table = tables[0]
            if number == 1:
                intro = page.crop((0, 0, page.width, table.bbox[1])).extract_text() or ""
                lines = [line.strip() for line in intro.splitlines() if line.strip()]
                if len(lines) < 3 or lines[-1] != "Specifications":
                    raise ValueError(f"{path.name}, page 1: cannot identify product title and overview")
                name, overview = lines[0], clean(" ".join(lines[1:-1]))

            page_text[number] = clean(page.extract_text())
            header, *rows = table.extract()
            if [clean(cell) for cell in header] != PDF_HEADER or not rows:
                raise ValueError(f"{path.name}, page {number}: missing or unexpected specification columns")
            for index, row in enumerate(rows, start=1):
                values = [clean(cell) for cell in row]
                if len(values) != 3 or not all(values):
                    raise ValueError(f"{path.name}, page {number}, spec row {index}: incomplete table row")
                spec_type, attribute, raw = values
                mode = MODE.search(attribute)
                value, minimum, maximum, unit = parse_value(raw)
                specs.append(dict(zip(SPEC_COLUMNS, (
                    f"{product_id}:p{number}:r{index}", product_id, name, spec_type, attribute,
                    mode.group(1) if mode else None, raw, value, minimum, maximum, unit,
                    path.name, number, None, None,
                ), strict=True)))

    identity = {row["attribute"]: row["raw_value"] for row in specs if row["spec_type"] == "Identity"}
    manufacturer = identity.get("Manufacturer") or ("NVIDIA" if path.name.startswith("NVIDIA_") else None)
    product = (product_id, name, manufacturer, identity.get("Device Type"), overview, path.name, len(page_text))
    return product, specs, page_text


def apply_overrides(specs, sources, overrides):
    annotated = set()
    for override in overrides:
        filename, page = override["source_filename"], override["page_num"]
        finding = override["audit_id"]
        for evidence in override["evidence"]:
            source_page = sources.get(evidence["source_filename"], {}).get(evidence["page_num"], "")
            if clean(evidence["expected_text"]) not in source_page:
                raise ValueError(f"Override {finding}: expected evidence changed or missing in "
                                 f"{evidence['source_filename']}, page {evidence['page_num']}")
        for item in override["rows"]:
            attribute = item["attribute"]
            matches = [row for row in specs if (row["source_filename"], row["page_num"], row["attribute"])
                       == (filename, page, attribute)]
            if len(matches) != 1 or matches[0]["raw_value"] != item["expected_raw_value"]:
                raise ValueError(f"Override {finding}: expected one matching row in {filename}, "
                                 f"page {page}, {attribute} = {item['expected_raw_value']!r}")
            row = matches[0]
            if row["spec_id"] in annotated:
                raise ValueError(f"Override {finding}: duplicate annotation for {row['spec_id']}")
            annotations = item["set"]
            if not annotations or annotations.keys() - {"option_status", "applies_to"}:
                raise ValueError(f"Override {finding}: only option_status and applies_to may be annotated")
            row.update(annotations)
            annotated.add(row["spec_id"])
    return len(annotated)


def add_table(workbook, name, columns, rows, widths, wrap=()):
    sheet = workbook.create_sheet(name)
    sheet.append(columns)
    for row in rows:
        sheet.append(row)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
            if cell.column in wrap:
                cell.alignment = Alignment(vertical="center", wrap_text=True)
        if wrap:
            sheet.row_dimensions[sheet.max_row].height = 44 if name == "2_Specs" else 66
    table = Table(displayName=name[2:].replace("_", ""), ref=sheet.dimensions)
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    sheet.add_table(table)
    sheet.freeze_panes = "A2"
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="203D58")
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width


def build(pdf_dir, output, config_dir=ROOT / "config"):
    pdfs = sorted(pdf_dir.glob("*.pdf"), key=lambda path: path.name.casefold())
    if not pdfs:
        raise ValueError(f"No PDFs found in {pdf_dir}. Pass the directory containing the PDF files.")

    products, specs, sources = [], [], {}
    for path in pdfs:
        product, rows, page_text = read_datasheet(path)
        products.append(product)
        specs.extend(rows)
        sources[path.name] = page_text
    if len({product[0] for product in products}) != len(products):
        raise ValueError("Duplicate product ID. Check the datasheet filenames.")

    overrides = json.loads((config_dir / "spec_overrides.json").read_text(encoding="utf-8"))
    annotated_count = apply_overrides(specs, sources, overrides)
    with (config_dir / "comparison_rules.csv").open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != RULE_COLUMNS:
            raise ValueError("Unexpected header in comparison_rules.csv")
        rules = list(reader)

    workbook = Workbook()
    workbook.remove(workbook.active)
    add_table(workbook, "1_Products", PRODUCT_COLUMNS, products, (43, 38, 19, 23, 90, 58, 13), wrap=(5,))
    add_table(workbook, "2_Specs", SPEC_COLUMNS, (tuple(row[key] for key in SPEC_COLUMNS) for row in specs),
              (49, 43, 38, 19, 42, 23, 52, 13, 12, 12, 12, 57, 12, 17, 16), wrap=(5, 7))
    add_table(workbook, "3_Comparison_Rules", RULE_COLUMNS,
              (tuple(rule[key] for key in RULE_COLUMNS) for rule in rules), (30, 96, 50, 19), wrap=(2, 3))
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, suffix=".xlsx", delete=False) as temp:
        temporary_path = Path(temp.name)
    try:
        workbook.save(temporary_path)
        temporary_path.replace(output)
    finally:
        temporary_path.unlink(missing_ok=True)
    return len(products), sum(len(pages) for pages in sources.values()), len(specs), annotated_count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf_dir", type=Path, help="Directory containing the datasheet PDFs")
    parser.add_argument("--output", type=Path, default=ROOT / "outputs" / "catalog.xlsx")
    args = parser.parse_args()
    try:
        products, pages, specs, annotated = build(args.pdf_dir, args.output)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Catalog build failed: {error}\n")
    print(f"Wrote {args.output} ({products} products, {pages} pages, {specs} specs, {annotated} annotated rows)")


if __name__ == "__main__":
    main()
