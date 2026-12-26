# Rapidflare demo agent

The demo runs through the Codex CLI with ChatGPT authentication. It reads the two evidence sheets in the repository’s Excel catalog and supplies them to the agent alongside the authored comparison rules in `agent_instructions.md`. It sends this material to ChatGPT at query time and can record the answers in Markdown.

From the repository root, install `requirements.txt`, sign in with `codex login`, and run:

```powershell
python demo/demo_agent.py --queries-file demo/demo_queries.md --output outputs/rapidflare-demo-run.md
```

The two enclosure-fit regression questions are in `scope_queries.md`. Run them with the same command and use that file as `--queries-file`.

For a live question:

```powershell
python demo/demo_agent.py --query "Which JetPack version does the J2012 list?"
```

The demo supplies the entire 20-product workbook at query time so a cross-catalog filter can consider every product. It uses a fresh session in an empty working directory and rejects runs with tool activity. The workbook hash in the recorded run identifies the evidence version. The agent cites original PDF filenames and physical page numbers from the workbook. A later run may phrase the same evidence differently.
