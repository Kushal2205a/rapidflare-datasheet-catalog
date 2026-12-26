"""Give the Rapidflare agent a fresh evidence snapshot from the Excel catalog."""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import load_workbook


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def records(sheet):
    rows = iter(sheet.values)
    columns = next(rows)
    for row in rows:
        yield dict(zip(columns, row, strict=True))


def catalog_context(path):
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        products = list(records(workbook["1_Products"]))
        specs_by_product = {product["product_id"]: [] for product in products}
        for row in records(workbook["2_Specs"]):
            annotations = [f"{key}: {row[key]}" for key in ("operating_mode", "option_status", "applies_to", "unit")
                           if row[key] is not None]
            details = f" [{'; '.join(annotations)}]" if annotations else ""
            specs_by_product[row["product_id"]].append(
                f"p. {row['page_num']} | {row['spec_type']} | {row['attribute']} = {row['datasheet_value']}{details}"
            )
    finally:
        workbook.close()

    lines = ["## Catalog evidence"]
    for product in products:
        lines.append(f"### {product['product_name']} | {product['source_filename']}")
        lines.append(f"p. {product['product_name_source_page']} product name: {product['product_name']}")
        if product["manufacturer"]:
            page = product["manufacturer_source_page"]
            provenance = f"p. {page}" if page else product["manufacturer_source"]
            lines.append(f"{provenance} manufacturer: {product['manufacturer']}")
        if product["product_type"]:
            lines.append(f"p. {product['product_type_source_page']} product type "
                         f"({product['product_type_source']}): {product['product_type']}")
        lines.append(f"p. 1 overview: {product['page_1_overview']}")
        lines.extend(specs_by_product[product["product_id"]])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    questions = parser.add_mutually_exclusive_group(required=True)
    questions.add_argument("--query", help="One customer question")
    questions.add_argument("--queries-file", type=Path, help="Plain text or Markdown customer questions")
    parser.add_argument("--catalog", type=Path, default=ROOT / "outputs" / "catalog.xlsx")
    parser.add_argument("--output", type=Path, help="Record the answers and questions as Markdown")
    args = parser.parse_args()
    codex = shutil.which("codex.exe") or shutil.which("codex.cmd") or shutil.which("codex")
    if not codex:
        parser.exit(1, "Codex CLI is required. Run codex login before launching the demo.\n")

    query = args.query if args.query else args.queries_file.read_text(encoding="utf-8")
    instructions = (HERE / "agent_instructions.md").read_text(encoding="utf-8")
    evidence = catalog_context(args.catalog)
    prompt = f"{instructions}\n\n{evidence}\n\n## Customer questions\n{query}\n"
    with TemporaryDirectory() as session_dir:
        result = subprocess.run(
            [codex, "exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check",
             "--sandbox", "read-only", "--color", "never", "--json", "-"],
            input=prompt.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=session_dir, check=False,
        )
    if result.returncode:
        # Codex stderr can echo the full input. Show only its final diagnostic lines.
        diagnostics = result.stderr.decode("utf-8", errors="replace").strip().splitlines()[-10:]
        parser.exit(result.returncode, "Demo agent failed.\n" + "\n".join(diagnostics) + "\n")
    events = [json.loads(line) for line in result.stdout.decode("utf-8").splitlines() if line.strip()]
    messages = []
    for event in events:
        if not event["type"].startswith("item."):
            continue
        item = event["item"]
        if item["type"] not in {"agent_message", "reasoning"}:
            parser.exit(1, f"Demo agent attempted an action outside the supplied prompt: {item['type']}\n")
        if event["type"] == "item.completed" and item["type"] == "agent_message":
            messages.append(item["text"])
    answer = messages[-1].strip() if messages else ""
    if not answer:
        parser.exit(1, "Demo agent returned an empty answer.\n")
    if args.output:
        digest = hashlib.sha256(args.catalog.read_bytes()).hexdigest()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            f"# Rapidflare demo run\n\nAgent runtime: Codex CLI with ChatGPT authentication. "
            f"Fresh session with no tool activity. Catalog workbook was the only product evidence.\n\n"
            f"Catalog SHA-256: `{digest}`\n\n## Questions\n\n{query.strip()}\n\n## Recorded answers\n\n{answer}\n",
            encoding="utf-8",
        )
    sys.stdout.buffer.write((answer + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
