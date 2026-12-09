<div align="center">

# Vectoriis

**A Vietnamese-language telesales agent that remembers every customer across sessions and channels.**

LangGraph · FastAPI · Next.js · Hybrid RAG · Streaming ASR · MCP

</div>

<p align="center">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-2438ff">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-12163a">
  <img alt="Node 22" src="https://img.shields.io/badge/node-22-12163a">
  <img alt="Docker Compose" src="https://img.shields.io/badge/docker-compose-12163a">
</p>

> Built by **Team 10** for **SUDO CODE 2026** (Round 1, Ho Chi Minh City), an e-commerce call-center challenge.
> The competition evaluation is finished; this repo is the cleaned-up, portfolio version.

---

## What it does

A telesale agent normally forgets the customer the moment a call ends. Vectoriis keeps context so the customer never has to repeat themselves:

- **Three-tier memory** keeps working, session and long-term context across calls and channels (web chat, Telegram, voice).
- **Call Brief** gives a short summary the moment a customer comes back, so the agent starts informed.
- **Hybrid RAG** (BGE-M3 dense + BM25, fused with RRF) grounds answers in product, price and policy data to cut hallucinated promotions.
- **Tool use over five MCP servers** covers catalog, inventory, pricing, orders and CRM, behind guardrails (PII masking, tool gating, answer checks).
- **Knowledge Gap Loop** captures questions the agent could not answer, routes them to human review, adds the approved knowledge and re-tests, with **no model fine-tuning**.
- **Local streaming ASR** transcribes Vietnamese calls (Zipformer RNN-T with VAD and diarization).

## Results

Measured on synthetic data, so read these as a controlled comparison and not a production claim.

| Metric                           | No-memory baseline | With memory        | Change                     |
| -------------------------------- | ------------------ | ------------------ | -------------------------- |
| Redundant-question rate (RQR) ↓  | 65.4% (17/26)      | **18.2%** (2/11)   | 72.2% relative reduction   |
| Context carryover (CCR) ↑        | 0% (0/104)         | **93.3%** (97/104) | +93.3 points               |
| Task success (TSR) ↑             | 81.2% (26/32)      | **100%** (32/32)   | +18.8 points               |
| Price/promo hallucination rate ↓ | 6.5% (5/77)        | **4.0%** (4/99)    | −2.5 points                |
| ASR WER / CER                    | n/a                | **9.6% / 4.6%**    | 4 TTS samples, local model |

_Single run per configuration on 32 scenarios (245 turns), 27 Nov 2026, with automatic labels that were not hand-reviewed (details in [`docs/reports/eval-report.md`](docs/reports/eval-report.md)). RQR counts are small, so treat that figure as indicative._

Dataset: 301 synthetic transcripts, 222 generated audio files (3.51 h), 202 simulated customers (72 multi-session, 36 multi-channel).

## Architecture

![System architecture](docs/architecture/vectoriis-system-architecture.svg)

![Agent graph](docs/architecture/vectoriis-langgraph-slide.png)

```text
Browser → Next.js (API proxy holds the token) → FastAPI → LangGraph agent
        → tools (MCP) + memory + RAG → answer + trace
```

Docs: [index](docs/index.md) · [architecture overview](docs/architecture/overview.md) · [graph flow](docs/architecture/graph-flow.md) · [RAG report](docs/reports/rag-report.md) · [evaluation report](docs/reports/eval-report.md) · [ASR report](docs/reports/asr-report.md)

## Data

- `datasets/telesales-v1/` holds a **small sample** of the synthetic dataset (the generator in `tools/data-generation/` rebuilds the full set).
- `reference/` is competition data supplied by the organizers (policies, catalog, test set) and is used by the agent and evaluation tools. It belongs to the organizers and is included here for reproducibility; do not reuse it outside the competition without their permission.

## Tech stack

| Layer         | Tech                                                                     |
| ------------- | ------------------------------------------------------------------------ |
| Agent         | LangGraph, DeepSeek/OpenAI via a provider abstraction, MCP               |
| Backend       | Python, FastAPI, typed OpenAPI contract                                  |
| Retrieval     | BGE-M3 (1024-d), BM25, Reciprocal Rank Fusion, Qdrant                    |
| Speech        | sherpa-onnx Zipformer RNN-T (streaming), Silero VAD, speaker diarization |
| Data          | PostgreSQL / Supabase, migrations and seeds                              |
| Frontend      | Next.js, TypeScript, custom animated UI                                  |
| Observability | Langfuse tracing, trace-schema validation                                |
| Ops           | Docker Compose (CPU and NVIDIA GPU variants), GitHub Actions CI, pytest  |

## Run it

```sh
git clone https://github.com/lngphgthao/sc2026-telesale-agent.git && cd SC2026
cp .env.example .env        # add your DEEPSEEK_API_KEY
docker compose build
docker compose up -d        # web UI :3000, API docs :8000/docs
```

First run downloads about 2.3 GB of models. Needs Docker, 8 GB RAM and about 20 GB of disk. GPU is optional. The web UI needs a staff account, and the evaluation and ASR commands are all in the [operator runbook](docs/guides/running-eval.md) (Vietnamese). Development setup: [`docs/development/local-setup.md`](docs/guides/local-setup.md).

## Team

<table width="100%">
  <tr>
    <td align="center" colspan="3">
      <img src="https://github.com/tuannvhust.png?size=150" width="150" height="150" alt="Nguyen Van Tuan"><br>
      <a href="https://github.com/tuannvhust">Nguyen Van Tuan</a><br>
      Mentor
    </td>
  </tr>
  <tr>
    <td align="center" width="33%">
      <img src="https://github.com/lngphgthao.png?size=150" width="150" height="150" alt="Lê Ngọc Phương Thảo"><br>
      <a href="https://github.com/lngphgthao">Lê Ngọc Phương Thảo</a><br>
      Mentee
    </td>
    <td align="center" width="33%">
      <img src="https://github.com/itisktruc.png?size=150" width="150" height="150" alt="Đặng Kim Trúc"><br>
      <a href="https://github.com/itisktruc">Đặng Kim Trúc</a><br>
      Mentee
    </td>
    <td align="center" width="33%">
      <img src="https://github.com/dangthevy.png?size=150" width="150" height="150" alt="Đặng Thế Vỹ"><br>
      <a href="https://github.com/dangthevy">Đặng Thế Vỹ</a><br>
      Mentee
    </td>
  </tr>
</table>

## License

Released under the [MIT License](LICENSE). The license covers this project's own code. Third-party models (BGE-M3, Zipformer ASR, Silero VAD, Qwen) are downloaded at setup and keep their own licenses.
