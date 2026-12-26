"""Extract the supplied datasheet layout into a three-sheet Excel catalog."""

import argparse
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
    "product_id", "product_name", "manufacturer", "product_type", "page_1_overview",
    "source_filename", "product_name_source_page", "manufacturer_source_page",
    "manufacturer_source", "product_type_source_page", "product_type_source",
)
SPEC_COLUMNS = (
    "spec_id", "product_id", "product_name", "spec_type", "attribute", "operating_mode",
    "datasheet_value", "numeric_val", "min_val", "max_val", "unit", "source_filename", "page_num",
    "option_status", "applies_to",
)
NUMBER = r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
UNIT = r"GB/s|TFLOPS|GFLOPS|TOPS|GbE|MHz|GHz|VDC|°C|GB|W|V|kg|g|mm|%"
SIMPLE_VALUE = re.compile(
    rf"(?P<low>{NUMBER})(?:\s*[–—~\-]\s*(?P<high>{NUMBER}))?\s*(?P<unit>{UNIT})?"
)
ATTRIBUTE_UNIT = re.compile(rf"\((?P<unit>{UNIT})\)$")
MODE = re.compile(r",\s*(Super mode)(?=\s*(?:\(|$))", re.IGNORECASE)
OPTIONAL_POE = re.compile(
    r"\(\s*(?:poe\s+opt(?:ional)?\.?|optional\s+poe)\s*\)"
    r"|(?:^|[,;])\s*(?:optional\s+poe|poe\s+optional)\s*(?=[,;.]|$)",
    re.IGNORECASE,
)
POE_FIELDS = {("I/O", "PoE"), ("I/O", "PoE Port Count"), ("Power", "PoE Standard")}
DIMENSION = r"\d+(?:\.\d+)?"
DIMENSIONS = re.compile(rf"({DIMENSION})\s*[x×]\s*({DIMENSION})\s*[x×]\s*({DIMENSION})\s*mm\b", re.I)
MODULE_FORM = re.compile(rf"\d+-pin\s+(?:SO-DIMM|B2B)\s*\({DIMENSION}\s*[x×]\s*{DIMENSION}\s*mm\)", re.I)
CARRIER_OR_MODULE = re.compile(r"\b(?:carrier(?: board)?|modules?)\b", re.I)
ASSEMBLED_SIZE = re.compile(r"\(\s*height includes [^)]*\bcarrier board\b[^)]*\bmodule\b[^)]*\)", re.I)


def clean(text):
    """Join PDF layout whitespace while keeping the source words and symbols."""
    return " ".join(text.split()) if text else ""


def parse_value(raw, attribute=""):
    match = SIMPLE_VALUE.fullmatch(raw)
    if not match:
        return None, None, None, None
    low, high, unit = match.groups()
    if unit is None:
        heading_unit = ATTRIBUTE_UNIT.search(attribute)
        if heading_unit:
            unit = heading_unit["unit"]
    low = parse_number(low)
    if high is None:
        return low, None, None, unit
    high = parse_number(high)
    return (None, low, high, unit) if low <= high else (None, None, None, None)


def parse_number(text):
    digits = text.replace(",", "")
    return float(digits) if "." in digits else int(digits)


def product_type_identity(rows):
    table_row = unique_spec(rows, "Identity", "Device Type")
    if table_row:
        return table_row["datasheet_value"], table_row["page_num"], "Specifications: Device Type"
    return None, None, None


def read_datasheet(path):
    specs = []
    product_id = path.stem.removesuffix("_datasheet")
    with pdfplumber.open(path) as pdf:
        page_count = len(pdf.pages)
        if not page_count:
            raise ValueError(f"{path.name}: no PDF pages")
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
                intro_page = number

            header, *rows = table.extract()
            if [clean(cell) for cell in header] != PDF_HEADER or not rows:
                raise ValueError(f"{path.name}, page {number}: missing or unexpected specification columns")
            for index, row in enumerate(rows, start=1):
                values = [clean(cell) for cell in row]
                if len(values) != 3 or not all(values):
                    raise ValueError(f"{path.name}, page {number}, spec row {index}: incomplete table row")
                spec_type, attribute, raw = values
                mode = MODE.search(attribute)
                value, minimum, maximum, unit = parse_value(raw, attribute)
                specs.append(dict(zip(SPEC_COLUMNS, (
                    f"{product_id}:p{number}:r{index}", product_id, name, spec_type, attribute,
                    mode.group(1) if mode else None, raw, value, minimum, maximum, unit,
                    path.name, number, None, None,
                ), strict=True)))

    maker = unique_spec(specs, "Identity", "Manufacturer")
    if maker:
        manufacturer, maker_page, maker_source = maker["datasheet_value"], maker["page_num"], "Specifications: Manufacturer"
    elif path.name.startswith("NVIDIA_"):
        manufacturer, maker_page, maker_source = "NVIDIA", None, "Filename prefix"
    else:
        manufacturer, maker_page, maker_source = None, None, None
    product_type, type_page, type_source = product_type_identity(specs)
    product = (product_id, name, manufacturer, product_type, overview, path.name,
               intro_page, maker_page, maker_source, type_page, type_source)
    return product, specs, page_count


def annotate_optional_poe(overview, specs):
    """Apply an explicit product-level option to a single unambiguous PoE row group."""
    if not OPTIONAL_POE.search(overview):
        return 0
    rows = [row for row in specs if (row["spec_type"], row["attribute"]) in POE_FIELDS]
    if len({row["attribute"] for row in rows}) != len(rows):
        return 0
    if not any(row["attribute"] == "PoE" and row["datasheet_value"].casefold() == "yes" for row in rows):
        return 0
    for row in rows:
        row["option_status"] = "Optional"
    return len(rows)


def unique_spec(rows, spec_type, attribute):
    matches = [row for row in rows if (row["spec_type"], row["attribute"]) == (spec_type, attribute)]
    return matches[0] if len(matches) == 1 else None


def module_form_key(rows, form):
    platform = unique_spec(rows, "Compatibility", "Compute Platforms")
    family = unique_spec(rows, "Compatibility", "Compute Module Families")
    if platform and family and form and MODULE_FORM.fullmatch(form["datasheet_value"]):
        return platform["datasheet_value"], family["datasheet_value"], form["datasheet_value"]
    return None


def annotate_component_scope(datasheets):
    """Require module corroboration or an explicit assembled-size description."""
    module_forms = set()
    for product, rows, _ in datasheets:
        if product[3] == "System-on-Module":
            key = module_form_key(rows, unique_spec(rows, "Mechanical", "Form Factor"))
            if key:
                module_forms.add(key)

    count = 0
    for product, rows, _ in datasheets:
        overview = product[4]
        if product[3] != "Developer Kit":
            continue
        form = unique_spec(rows, "Mechanical", "Form Factor")
        if CARRIER_OR_MODULE.search(overview) and module_form_key(rows, form) in module_forms:
            form["applies_to"] = "module"
            count += 1

        dimensions_row = unique_spec(rows, "Mechanical", "Dimensions")
        table_size = DIMENSIONS.fullmatch(dimensions_row["datasheet_value"]) if dimensions_row else None
        if table_size is None:
            continue
        for overview_size in DIMENSIONS.finditer(overview):
            if (tuple(map(float, table_size.groups())) == tuple(map(float, overview_size.groups()))
                    and ASSEMBLED_SIZE.match(overview[overview_size.end():].lstrip())):
                dimensions_row["applies_to"] = "kit"
                count += 1
                break
    return count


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


def build(pdf_dir, output):
    pdfs = sorted(pdf_dir.glob("*.pdf"), key=lambda path: path.name.casefold())
    if not pdfs:
        raise ValueError(f"No PDFs found in {pdf_dir}. Pass the directory containing the PDF files.")

    datasheets = [read_datasheet(path) for path in pdfs]
    products = [product for product, _, _ in datasheets]
    if len({product[0] for product in products}) != len(products):
        raise ValueError("Duplicate product ID. Check the datasheet filenames.")

    poe_count = sum(annotate_optional_poe(product[4], rows) for product, rows, _ in datasheets)
    scope_count = annotate_component_scope(datasheets)
    specs = [row for _, rows, _ in datasheets for row in rows]
    workbook = Workbook()
    workbook.remove(workbook.active)
    add_table(workbook, "1_Products", PRODUCT_COLUMNS, products,
              (43, 38, 19, 23, 90, 58, 27, 27, 35, 27, 34), wrap=(5,))
    add_table(workbook, "2_Specs", SPEC_COLUMNS, (tuple(row[key] for key in SPEC_COLUMNS) for row in specs),
              (49, 43, 38, 19, 42, 23, 52, 13, 12, 12, 12, 57, 12, 17, 16), wrap=(5, 7))
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, suffix=".xlsx", delete=False) as temp:
        temporary_path = Path(temp.name)
    try:
        workbook.save(temporary_path)
        temporary_path.replace(output)
    finally:
        temporary_path.unlink(missing_ok=True)
    return len(products), sum(pages for _, _, pages in datasheets), len(specs), poe_count, scope_count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf_dir", type=Path, help="Directory containing the datasheet PDFs")
    parser.add_argument("--output", type=Path, default=ROOT / "outputs" / "catalog.xlsx")
    args = parser.parse_args()
    try:
        products, pages, specs, poe, scope = build(args.pdf_dir, args.output)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Catalog build failed: {error}\n")
    print(f"Wrote {args.output} ({products} products, {pages} pages, {specs} specs, "
          f"{poe} optional-PoE labels, {scope} component-scope labels, all derived by code)")


if __name__ == "__main__":
    main()
