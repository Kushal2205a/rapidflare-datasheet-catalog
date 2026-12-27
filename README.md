# Rapidflare datasheet catalog

A Python script turns 20 datasheets into an Excel catalog with two sheets. It reads the tables and the overview of the product in each PDF and runs on your computer without calling an AI model. The demo agent uses the workbook to answer product questions.

## How it works

![Workflow showing Python turning datasheets into an Excel catalog and the agent using it to answer questions with PDF and page citations](docs/workflow.svg)

## Build the catalog

Install Python 3.10 or newer, unzip the supplied `fde-datasheets.zip`, and open PowerShell in the folder containing `build_catalog.py`.

Run the first command to install what the script needs. In the second command, replace the path in quotes with the path to the folder that contains the PDF files. Keep the quotes.

```powershell
python -m pip install -r requirements.txt
python build_catalog.py "C:\path\to\fde-datasheets\datasheets"
```

A successful build replaces the local copy of `outputs/catalog.xlsx`. If the build fails, the existing copy stays intact. Close the workbook in Excel before rebuilding, or use `--output` to save a separate copy.

## Workbook

### Why I chose two sheets

All the datasheets don't report the same specs. Some list more than one value for the same spec. I gave each product one row in Products for its name, manufacturer, and overview of the product. In Specs, each value gets its own row with the PDF filename and page number.

One big sheet would need extra columns for features and modes that only some products have. A design with more sheets would ask the script to work out more connections between specs, even when the PDF doesn't explain them. Two sheets give the agent enough to compare products and show where each answer came from.

| Sheet | Contents |
| --- | --- |
| `1_Products` | One row per product, with its name, manufacturer, product type when stated, and an overview of the product from page 1. The sheet records the PDF filename and the page for details taken from the PDF. |
| `2_Specs` | One row per specification in the PDF table. It keeps the original spec name and value, the PDF filename and page number, and numbers and units for filtering where available. It also records conditions such as Super mode or optional features when the PDF supports them. |

### How to read the catalog

These notes explain where values come from and why some cells are blank.

**Manufacturer.** If the PDF lists a manufacturer in its specs table, the catalog records the manufacturer's name and the page where it appears. For NVIDIA files without that row, the script takes the name from the start of the filename. The source says "Filename prefix" and the page is blank.

**Numbers and units.** The catalog keeps each value as written in the PDF. It puts simple numbers and ranges into separate columns so you can filter them in Excel. For memory bandwidth, the unit comes from the spec name when the value only shows a number.

**Product type.** The catalog uses the Device Type row when the PDF has one. If that row is missing, the catalog leaves the type blank and the agent can check the overview of the product for details.

See the [demo instructions and recorded answers](demo/).

## Extraction limits

### Where the extraction fell short

The workbook keeps a product's overall size in one cell and has no separate numeric width field. For example, the IGX Thor Developer Kit Mini lists its overall size as `243.19 × 112.4 × 56.88 mm`. If someone asks whether it fits in a space 110 mm wide, the agent can explain that the answer depends on how the kit is positioned. I would add separate length, width, and height columns only where the PDF makes clear which number describes each side.

### What would break with a different PDF layout

**Product name and overview.** The script expects the product name and an overview of the product on page 1, above the specs table. If the first page is a cover or the overview is on a different page, the build can stop.

**Spec tables.** The script expects one table per page with the same three headings: Spec type, Attribute, and Value. Different headings, multiple tables on a page, or a table that continues without its headings can stop the build. If that happens, the script saves no new workbook and leaves any existing copy intact.

**Notes outside the table.** A footnote can change what a spec means. If a new datasheet puts an option or test condition below the table, the script may save the value and miss the note. Different wording can also leave a label blank, such as whether dimensions describe a kit or its module.

**Scanned pages.** The script reads text from the PDF. A scan with no selectable text would need text recognition first.

### Where an LLM would have helped

An LLM could help when a new datasheet is arranged differently. It could find related details across the page and suggest which fields they belong in, such as product name, specification, value, or condition. For example, it might connect "PoE: Yes" in a table with a note below saying it is optional, or connect a temperature rating with a footnote that tells you when it applies. These notes give conditions that the table alone leaves out.

## What I changed after reviewing the catalog

**Operating Mode.** I considered removing this column because only 16 of the 466 spec rows use it. I kept it because the mode can change the answer. The Jetson Orin Nano 8GB lists two power ranges. One is labeled Super mode, and the other has no mode label. When someone asks about Super mode, the column helps the agent find the right range.

**Product Type.** I first used the PDF table and checked the overview when the table gave no type. During review, I realized the overview might describe a part the product supports. I removed that fallback and kept only the type from the table. If the table gives no type, I leave the field blank.
