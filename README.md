# Rapidflare datasheet catalog

The Python ingestion pipeline reads this pack’s datasheet tables and page 1 overviews and produces a three-tab Excel workbook. Ingestion runs locally with zero LLM calls. The workbook supplies evidence and comparison rules to the querying agent.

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
| `1_Products` | One row per datasheet in this pack. Includes a filename-derived product ID, title, manufacturer, source-listed device type, page 1 overview, filename and page count. Manufacturer comes from the identity row or the `NVIDIA_` filename prefix. Blank device type means the table did not supply it. |
| `2_Specs` | One row per original table entry. Includes the original attribute and value, PDF filename and physical page number, plus an explicit mode, parsed scalar or range, and reviewed labels where available. Spec IDs use product, physical page and one-based row position within the printed table body. |
| `3_Comparison_Rules` | Guidance for the agent, affected products and audit IDs. Load the rules before answering and consult the product overview alongside spec rows. |

PDF line wrapping is normalized to spaces. Scalar and range parsing applies to whole values with supported units or no unit. Compound ratings and multi-part dimensions stay in `raw_value`. The pipeline expects the supplied layout with a product heading and overview on page 1 and one table with `Spec type`, `Attribute` and `Value` columns per page. A missing or malformed table stops the build. Blank numeric and annotation cells carry no inferred value.

## Known ambiguities and reviewed annotations

- **A04, Seeed J2012.** Page 1 says `PoE opt` in the overview and `Yes` in the table. Three related rows carry `option_status = Optional` so a PoE filter can return a conditional match.
- **A01, IGX Thor Developer Kit Mini.** The assembled dimensions and the module form factor appear together on page 1. The `Dimensions` and `Form Factor` rows carry `applies_to = kit` and `applies_to = module`, respectively. The standalone IGX T5000 sheet corroborates the module form factor.
- **A09, Jetson Orin Nano 8GB.** The 67 TOPS figure and 7–25 W envelope are explicitly labeled Super mode. The agent pairs them by mode and retains the source’s unqualified 40 TOPS and 7–15 W rows.
- **A13, Neousys NRU-120S.** The system and host-module sheets use different or incompletely stated benchmark bases. The agent cites both claims when needed and compares like bases.

The first two items are the complete set of reviewed annotations in `config/spec_overrides.json`. For each change, open the cited PDF page, confirm the exact row and supporting passage, and record the reason. The script requires a unique matching row, the expected raw value and the supporting source text before applying any annotation. A mismatch stops the build before replacing the workbook. The annotations preserve the original cell values.

## Verification

```powershell
python -m unittest discover -s tests
$env:CATALOG_TEST_PDF_DIR = 'C:\path\to\fde-datasheets\datasheets'
python -m unittest discover -s tests
```

The second invocation also builds and reopens the workbook against the supplied pack. It checks 20 products, 25 pages, 466 spec rows, page-level citations and the audited option, mode and fit cases.
