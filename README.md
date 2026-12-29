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
| `2_Specs` | One row per specification in the PDF table. It keeps the original spec name and value, the PDF filename and page number, and numbers and units for filtering where available. The agent reads operating modes from the original spec names. |


## Extraction limits

### Where the extraction fell short

The workbook keeps a product's overall size in one cell and has no separate numeric width field. For example, the IGX Thor Developer Kit Mini lists its overall size as `243.19 × 112.4 × 56.88 mm`. If someone asks whether it fits in a space 110 mm wide, the agent can explain that the answer depends on how the kit is positioned. I would add separate length, width, and height columns only where the PDF makes clear which number describes each side.

### What would break with a different PDF layout

**Product name and overview.** The script expects the product name and an overview of the product on page 1, above the specs table. If the first page is a cover or the overview is on a different page, the build can stop.

**Spec tables.** The script expects one table per page with the same three headings: Spec type, Attribute, and Value. Different headings, multiple tables on a page, or a table that continues without its headings can stop the build. If that happens, the script saves no new workbook and leaves any existing copy intact.

**Notes outside the table.** A footnote can change what a spec means. If a new datasheet puts an option or test condition below the table, the script may save the value and miss the note.


### Where an LLM would have helped

An LLM could help when a new datasheet is arranged differently. It could find related details across the page and suggest which fields they belong in, such as product name, specification, value, or condition. For example, it might connect "PoE: Yes" in a table with a note below saying it is optional, or connect a temperature rating with a footnote that tells you when it applies. These notes give conditions that the table alone leaves out.

## What I changed after reviewing the catalog

**Operating mode.** I first used a separate column to show which figures applied to Super mode. I removed it because every Super mode entry already says so in its spec name. For example, the Jetson Orin Nano 8GB lists 7–15 W with no mode label and 7–25 W under “Power Envelope, Super mode.”

**Product type.** I first used the specifications table to find the product type and checked the overview if the table didn’t list one. I now leave the field blank in that case. I wanted to avoid hard-coding phrases to look for, because an overview can describe a part inside the product. For example, the Vecow EAC-2100 overview names the Jetson Xavier NX module inside the computer, but the table doesn’t give a type for the computer itself.
