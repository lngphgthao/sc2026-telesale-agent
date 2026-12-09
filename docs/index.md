# Documentation

Most reports and guides are written in Vietnamese. Each report starts with a short English summary.

## Architecture
- [Overview](architecture/overview.md): request path, folders, security boundaries
- [Agent graph flow](architecture/graph-flow.md): LangGraph nodes, routing and guardrails
- Diagrams: [system architecture](architecture/vectoriis-system-architecture.svg), [agent graph](architecture/vectoriis-langgraph-slide.svg)
- [History](architecture/history/): earlier ASR post-processing iterations (v12–v14)

## Reports
- [Agent evaluation](reports/eval-report.md): memory vs no-memory baseline on 32 scenarios
- [RAG evaluation](reports/rag-report.md): retrieval recall and refusal behaviour
- [ASR evaluation](reports/asr-report.md): WER/CER and the local speech pipeline (raw numbers in [`ASR_RESULTS.json`](ASR_RESULTS.json))

## Guides
- [Running the evaluation and web UI](guides/running-eval.md) (Vietnamese operator runbook)
- [ASR run guide](guides/asr-run.md)
- [Local development setup](guides/local-setup.md)
- [Testing and CI](guides/testing.md)

## Project page
- [`index.html`](index.html): the animated project landing page (GitHub Pages)
