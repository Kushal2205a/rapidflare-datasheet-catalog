# Rapidflare datasheet catalog

The Python ingestion pipeline reads this pack’s datasheet tables and page 1 overviews and produces a two-tab Excel workbook. Ingestion runs locally with zero LLM calls. The workbook supplies product and specification evidence to the querying agent.

## Build

From the repository root, using Python 3.10 or newer:

```powershell
python -m pip install -r requirements.txt
python build_catalog.py "C:\path\to\fde-datasheets\datasheets"
```

Pass the folder that directly contains the PDFs. The default workbook path is `outputs/catalog.xlsx`. Use `--output` to choose another path. The repository includes the generated catalog at `outputs/catalog.xlsx`. Git ignores source PDFs, ZIP archives and other generated workbooks.

## Workbook

| Tab | Contents |
| --- | --- |
| `1_Products` | One row per datasheet with the source filename. Product name has its own source page. `page_1_overview` names its source page directly. Product type and manufacturer cite explicit table rows when present. Total page count is reported by the build and checked by tests. |
| `2_Specs` | One row per original table entry. Attribute and `datasheet_value` preserve the source wording. Each row has a PDF filename and physical page number, plus `operating_mode`, parsed numeric fields and rule-derived labels where available. Spec IDs use product, physical page and one-based row position within the printed table body. |

Where a datasheet has no manufacturer field, NVIDIA is taken from the filename prefix. These cells are marked "Filename prefix" and have no page number.

PDF line wrapping is normalized to spaces. Scalar and range parsing applies to whole values with supported units or no unit. With a parsed number or range and no unit in the value, a recognized unit in trailing parentheses on the attribute supplies the Unit. Explicit value units take precedence. An unfamiliar unit in the value leaves the entire expression in `datasheet_value`, along with compound ratings and dimensions. An unfamiliar heading unit leaves Unit blank while retaining the parsed number. The pipeline expects the supplied layout with a product heading and overview on page 1 and one table with `Spec type`, `Attribute` and `Value` columns per page. A missing overview or malformed table stops the build.

Product type comes from an explicit `Device Type` row. Fifteen products have a type, including both developer kits. The Part II agent checks page 1 for clear descriptive evidence where the product type is blank.

## Reusable patterns

- **Reusable pattern, A04.** When an overview explicitly names optional PoE and the table has one unambiguous affirmative PoE group, the parser labels the PoE flag, count and standard `Optional` wherever those rows exist. This works across filenames. It labels three Seeed J2012 rows in the current pack. Unmatched wording, duplicate attributes or an explicit `No` leave the annotation blank for review.
- **Component scope, A01 and A02.** A developer-kit form factor is labeled `module` when the overview mentions a carrier or module, and a standalone module datasheet corroborates the connector format in the same platform and family. An assembled size gets the `kit` label when the size in the kit overview matches the table and its height description explicitly includes the carrier board and module. This covers the IGX Thor Mini form factor and dimensions and the Orin Nano Super Developer Kit form factor (D14). D14's assembled dimensions are unreported.
- **A09, Jetson Orin Nano 8GB.** The 67 TOPS figure and 7–25 W envelope are explicitly labeled Super mode. The agent pairs them by mode and retains the source’s unqualified 40 TOPS and 7–15 W rows.
- **A13, Neousys NRU-120S.** The system and host-module sheets use different or incompletely stated benchmark bases. The agent cites both claims when needed and compares like bases.

The script generates every product and spec row from the PDFs. The derived labels use deterministic text and table patterns developed and tested on this 20-datasheet pack. Coverage is limited to the wording and layouts those patterns recognize. For example, the assembled-size rule expects a matching dimension tuple followed by a height description that names the carrier board and module. Another wording for the same assembly may leave the label blank. A malformed source stops the build before replacing the workbook.

The Part II comparison rules are authored agent guidance in `demo/agent_instructions.md`. The demo loads them at query time alongside the catalog evidence. Run the five recorded questions using the commands in `demo/README.md`.

## Verification

```powershell
python -m unittest discover -s tests
$env:CATALOG_TEST_PDF_DIR = 'C:\path\to\fde-datasheets\datasheets'
python -m unittest discover -s tests
```

The second invocation also builds and reopens the workbook against the supplied pack. It checks 20 products, 25 pages, 466 spec rows, page-level citations, representative overview text and the audited option, mode and fit cases. The pack produces 17 heading-derived bandwidth units, 16 operating-mode labels, three optional-PoE labels and three component-scope labels.
