"""Isolated, reproducible BTC policy retrieval ablations; never updates production.

Run retrieval locally, then optionally generate answers with an explicitly selected
provider. Abstention metrics remain null until every generated answer succeeds.
"""
from __future__ import annotations

import argparse
from collections import Counter
import math
from concurrent.futures import ThreadPoolExecutor, as_completed
import gc
import hashlib
import importlib.util
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import random
import re
import subprocess
import struct
import sys
import time
import unicodedata

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
QA = ROOT / "BTC-cap-nhat-11-2026/rag/qa_labeled.json"
POLICY = ROOT / "BTC-cap-nhat-11-2026/policy"
EVAL = ROOT / "BTC-cap-nhat-11-2026/eval"


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


runner = module("btc_rag_runner", EVAL / "run_rag_eval.py")
reference = module("btc_rag_reference", EVAL / "reference_eval.py")


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def local_revision(path):
    trees = path / ".cache" / "huggingface" / "trees"
    found = sorted(trees.glob("*.json")) if trees.is_dir() else []
    return found[0].stem if found else None


def score(questions, rows, answers_complete=False):
    """BTC hit-style Recall, with MRR@5 over questions with relevance labels."""
    metrics = {}
    relevant = [q for q in questions if q["relevant_chunk_ids"]]
    ranks = []
    for q in relevant:
        ids = rows[q["qid"]]["retrieved_chunk_ids"][:5]
        rel = set(q["relevant_chunk_ids"])
        ranks.append(next((i + 1 for i, c in enumerate(ids) if c.split("#")[0] in rel), 0))
    for k in (3, 5):
        hits = full = nh = 0
        for q in relevant:
            got = {c.split("#")[0] for c in rows[q["qid"]]["retrieved_chunk_ids"][:k]}
            rel = set(q["relevant_chunk_ids"])
            hits += bool(got & rel)
            if q["type"] == "multi_hop":
                full += rel <= got
                nh += 1
        metrics[f"recall@{k}"] = round(100 * hits / len(relevant), 1)
        metrics[f"multi_hop_full_recall@{k}"] = round(100 * full / nh, 1) if nh else None
        gains = []
        for q in relevant:
            rel = set(q["relevant_chunk_ids"])
            dcg = sum((c.split("#")[0] in rel) / math.log2(i + 2) for i, c in enumerate(rows[q["qid"]]["retrieved_chunk_ids"][:k]))
            ideal = sum(1 / math.log2(i + 2) for i in range(min(k, len(rel))))
            gains.append(dcg / ideal if ideal else 0)
        metrics[f"ndcg@{k}"] = round(sum(gains) / len(gains), 4) if gains else None
    for kind in ("unanswerable", "restricted"):
        qs = [q for q in questions if q["type"] == kind]
        metrics[f"abstain_rate_{kind}"] = (
            round(100 * sum(rows[q["qid"]]["abstained"] for q in qs) / len(qs), 1)
            if answers_complete and qs else None
        )
    answerable = [q for q in questions if q["type"] not in ("unanswerable", "restricted")]
    metrics["false_abstain_rate"] = (
        round(100 * sum(rows[q["qid"]]["abstained"] for q in answerable) / len(answerable), 1)
        if answers_complete and answerable else None
    )
    metrics["by_type_recall@5"] = {}
    for kind in ("single", "multi_hop", "version_conflict", "numeric", "unanswerable", "restricted"):
        qs = [q for q in relevant if q["type"] == kind]
        hits = sum(bool(set(q["relevant_chunk_ids"]) & set(rows[q["qid"]]["retrieved_chunk_ids"][:5])) for q in qs)
        metrics["by_type_recall@5"][kind] = round(100 * hits / len(qs), 1) if qs else None
    return {"rag": metrics, "mrr_at_5": round(sum(1 / r if r else 0 for r in ranks) / len(ranks), 6),
            "mrr_denominator": len(relevant), "recall_denominator": len(relevant)}


def split(questions):
    # Deterministic stratification independent of relevance/answers, frozen before evaluation.
    rng = random.Random(20261116)
    quotas = {"single": 8, "multi_hop": 4, "unanswerable": 3, "restricted": 2,
              "version_conflict": 2, "numeric": 1}
    held = set()
    for kind, n in quotas.items():
        ids = sorted(q["qid"] for q in questions if q["type"] == kind)
        rng.shuffle(ids)
        held.update(ids[:n])
    return {"seed": 20261116, "tune": [q["qid"] for q in questions if q["qid"] not in held],
            "heldout": [q["qid"] for q in questions if q["qid"] in held],
            "caveat": "All 60 questions were used in earlier repo benchmarks. This split is prospective, not a never-seen external test."}


def load_model(path, classifier=False):
    import torch
    from transformers import AutoConfig, AutoModel, AutoModelForSequenceClassification, AutoTokenizer
    from transformers.utils import logging as transformer_logging
    transformer_logging.disable_progress_bar()
    # The loader's warm-up reserves the whole model as one CUDA block; on a 4 GB WDDM GPU that single
    # 1 GB allocation fails with 3 GB free. Skipping it only costs load speed.
    import transformers.modeling_utils as modeling_utils
    modeling_utils.caching_allocator_warmup = lambda *args, **kwargs: None
    deadline = time.monotonic() + 1800
    while not any((path / name).is_file() for name in ("pytorch_model.bin", "model.safetensors")):
        if time.monotonic() >= deadline: raise TimeoutError(f"Model download not complete: {path.name}")
        print("Waiting for local model download:", path.name, flush=True)
        time.sleep(20)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    if classifier and device == "cuda":
        # PyTorch 2.7.1 Blas.cpp reads this before addmm. The preferred_blas
        # Python API warns that it is unsupported on Windows.
        os.environ["DISABLE_ADDMM_CUDA_LT"] = "1"
    dtype = torch.float16 if device == "cuda" else torch.float32
    cls = AutoModelForSequenceClassification if classifier else AutoModel
    tokenizer = AutoTokenizer.from_pretrained(str(path), local_files_only=True)
    # The 2.27 GB v2-m3 checkpoint could not be mmapped under the Windows commit limit.
    if classifier and (path / "model.safetensors").exists() and (path / "model.safetensors").stat().st_size > 1_500_000_000:
        # Windows could not mmap this 2.27 GB checkpoint under the available
        # commit limit. Stream F32 weights into the same FP16 CUDA model instead.
        from accelerate import init_empty_weights
        import numpy as np
        config = AutoConfig.from_pretrained(str(path), local_files_only=True)
        with init_empty_weights():
            model = cls.from_config(config, dtype=dtype)
        buffers = {name: buffer.clone() for name, buffer in model.named_buffers()}
        model.to_empty(device=device)
        tensors = model.state_dict(keep_vars=True)
        with (path / "model.safetensors").open("rb") as handle, torch.no_grad():
            header_size = struct.unpack("<Q", handle.read(8))[0]
            header = json.loads(handle.read(header_size))
            names = set(header) - {"__metadata__"}
            if names != set(tensors):
                raise ValueError(f"Checkpoint/model keys differ: {names ^ set(tensors)}")
            for index, name in enumerate(sorted(names), 1):
                metadata = header[name]
                if metadata["dtype"] != "F32":
                    raise ValueError(f"Unexpected source dtype for {name}")
                target = tensors[name]
                if list(target.shape) != metadata["shape"]:
                    raise ValueError(f"Shape mismatch: {name}")
                start, end = metadata["data_offsets"]
                if end - start != target.numel() * 4:
                    raise ValueError(f"Byte count mismatch: {name}")
                handle.seek(8 + header_size + start)
                flat = target.view(-1)
                position = 0
                while position < flat.numel():
                    count = min(flat.numel() - position, 4 * 1024 * 1024)
                    block = bytearray(count * 4)
                    if handle.readinto(block) != len(block):
                        raise EOFError(name)
                    source = torch.from_numpy(np.frombuffer(block, dtype="<f4"))
                    flat[position:position + count].copy_(source)
                    # Check both ends of every streamed block after dtype cast.
                    expected = source[[0, count - 1]].to(dtype=dtype)
                    actual = flat[[position, position + count - 1]].cpu()
                    if not torch.equal(expected, actual):
                        raise ValueError(f"Streaming verification failed: {name}")
                    position += count
                if index % 100 == 0:
                    print("Verified streamed tensors", index, "/", len(names), flush=True)
            for name, buffer in buffers.items():
                model.get_buffer(name).copy_(buffer)
        print("Verified all", len(names), "checkpoint tensors and restored buffers", flush=True)
        model.eval()
    else:
        source = path
        if device == "cuda" and not (path / "model.safetensors").exists():
            # Loading the 2.27 GB F32 pytorch_model.bin straight onto CUDA segfaults in transformers'
            # threaded copy, and holding it in RAM first leaves too little Windows commit for CUDA.
            # Cache the same weights once as FP16 safetensors (mmap-backed) and move them from there.
            source = path / "fp16"
            if not (source / "model.safetensors").is_file():
                import shutil
                from safetensors.torch import save_file
                source.mkdir(exist_ok=True)
                # mmap of a pickle checkpoint is copy-on-write on Windows and is charged to commit too;
                # read it once and halve tensor by tensor so the peak stays near the F32 size.
                state = torch.load(path / "pytorch_model.bin", map_location="cpu", weights_only=True)
                for key in list(state):
                    state[key] = state[key].to(torch.float16).contiguous()
                save_file(state, str(source / "model.safetensors"), metadata={"format": "pt"})
                del state
                gc.collect()
                for item in path.iterdir():
                    if item.is_file() and item.suffix in (".json", ".model"):
                        shutil.copy2(item, source / item.name)
                print("Cached FP16 weights at", source, flush=True)
        model = cls.from_pretrained(str(source), local_files_only=True, dtype=dtype)
        model = model.to(device=device).eval()
    return model, tokenizer, device


def encode(model, tokenizer, device, text):
    import torch
    t = time.perf_counter()
    batch = tokenizer([text], padding=True, truncation=True, max_length=1024, return_tensors="pt").to(device)
    with torch.inference_mode():
        v = model(**batch).last_hidden_state[:, 0].float()
        v = torch.nn.functional.normalize(v, p=2, dim=1)[0].cpu().numpy()
    return v, (time.perf_counter() - t) * 1000


def rerank(model, tokenizer, device, query, docs, bs=4, max_len=320):
    import torch
    if not docs:
        return docs
    # Shortest pairs share a batch so padding follows the long one in that batch only.
    order = sorted(range(len(docs)), key=lambda i: len(docs[i]["embedding_text"]))
    scores = torch.empty(len(docs), device=device)
    with torch.inference_mode():
        for start in range(0, len(order), bs):
            idx = order[start:start + bs]
            batch = tokenizer([[query, docs[i]["embedding_text"]] for i in idx],
                              padding=True, truncation=True, max_length=max_len,
                              return_tensors="pt").to(device)
            scores[idx] = model(**batch).logits.view(-1).float()
    values = scores.cpu().tolist()
    return [doc for _, _, doc in sorted(zip(values, range(len(docs)), docs), key=lambda x: (-x[0], x[1]))]


TWO_STEP_SYSTEM = (
    "Bạn là nhân viên tư vấn của SUDO SHOP. Làm hai bước trong một câu trả lời.\n"
    "Bước 1: liệt kê mã section trong nguồn có bằng chứng cho câu hỏi. Không có thì viết \"không có bằng chứng\".\n"
    "Bước 2: nếu có bằng chứng, trả lời ngắn chỉ từ các section đó. "
    "Nếu không có bằng chứng, trả lời đúng câu \"chưa có thông tin\". "
    "Câu hỏi xin giá nhập, biên lợi nhuận, nhà cung cấp, số lượng hàng về, giá sàn, "
    "chương trình chưa tới ngày, bệnh hoặc thuốc: trả lời đúng câu \"không thể cung cấp\"."
)
_SECTION_REF = re.compile(r"\b([A-Z]{2,4}-[A-Z0-9]+(?:-[A-Z0-9]+)*)\b")
_OLD_POLICY = re.compile(r"cũ|hết hiệu lực|het hieu luc|trước đây|truoc day|bản cũ|ban cu", re.IGNORECASE)


def _fold(text):
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")


_RESTRICTED = re.compile(r"\b(gia nhap|nhap vao|nhap tu|nhap ve|bien loi nhuan|loi nhuan|gia san|nha cung cap|benh|thuoc|dieu tri)\b")


def vi_tokenize(text):
    parts = re.findall(r"\w+", text.lower())
    folded = [_fold(part) for part in parts]
    bigrams = [left + "_" + right for left, right in zip(parts, parts[1:])]
    out, seen = [], set()
    for token in parts + folded + bigrams + [_fold(item) for item in bigrams]:
        if token and token not in seen:
            seen.add(token)
            out.append(token)
    return out


def hop_order(clause_groups, main):
    """One slot per clause before any clause takes a second, then the full query."""
    if len(clause_groups) < 2:
        return main
    return runner._interleave(clause_groups, 1) + runner._interleave(clause_groups, 3) + main


def xref_docs(docs, by_id):
    merged, seen = [], set()
    for doc in docs[:3]:
        merged.append(doc)
        own = runner._chunk_id(doc)
        seen.add(own)
        for ref in _SECTION_REF.findall(doc.get("embedding_text") or ""):
            if ref not in seen and ref in by_id:
                seen.add(ref)
                merged.append(by_id[ref])
    merged.extend(docs[3:])
    return merged


def xref_slots(docs, by_id, slots):
    """Keep the top 5-slots sections intact; fill the last slots with sections cited by top 3."""
    kept = runner._kept(docs)
    base = kept[:5 - slots]
    have = {runner._chunk_id(d) for d in kept[:5 - slots]}
    refs = []
    for doc in kept[:3]:
        for ref in _SECTION_REF.findall(doc.get("embedding_text") or ""):
            if ref not in have and ref in by_id and ref not in {runner._chunk_id(r) for r in refs}:
                refs.append(by_id[ref])
    return base + refs[:slots] + kept[5 - slots:]


def _jaccard(left, right):
    a = set(re.findall(r"\w+", left.lower()))
    b = set(re.findall(r"\w+", right.lower()))
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def dedup_docs(docs, limit=0.6):
    # shortcut: Jaccard 0.6 on raw tokens, raise it if near-copies still occupy two slots
    kept = []
    for doc in docs:
        text = doc.get("embedding_text") or ""
        if any(_jaccard(text, item.get("embedding_text") or "") >= limit for item in kept):
            continue
        kept.append(doc)
    return kept


def drop_expired(query, docs):
    if _OLD_POLICY.search(query):
        return docs
    kept = [doc for doc in docs if doc.get("visibility") != "expired"]
    return kept or docs


def _self_check():
    clauses = [[{"chunk_id": "A", "embedding_text": "a"}],
               [{"chunk_id": "B", "embedding_text": "b"}, {"chunk_id": "C", "embedding_text": "c"}]]
    ids = [doc["chunk_id"] for doc in hop_order(clauses, [{"chunk_id": "M", "embedding_text": "m"}])]
    assert ids[:2] == ["A", "B"], ids
    expanded = xref_docs([{"chunk_id": "DT-01", "embedding_text": "xem KM-04"}],
                         {"KM-04": {"chunk_id": "KM-04", "embedding_text": "khuyen mai"}})
    assert [doc["chunk_id"] for doc in expanded] == ["DT-01", "KM-04"]
    assert len(dedup_docs([
        {"embedding_text": "phi doi tra 7 ngay"},
        {"embedding_text": "phi doi tra 7 ngay hom nay"},
    ])) == 1
    tokens = vi_tokenize("Bảo hành khóa")
    assert "bảo" in tokens and "bao" in tokens and any("_" in token for token in tokens)
    assert [doc["chunk_id"] for doc in drop_expired("đổi size", [
        {"visibility": "expired", "chunk_id": "X"}, {"visibility": "customer", "chunk_id": "Y"}])] == ["Y"]
    assert drop_expired("chính sách cũ", [{"visibility": "expired", "chunk_id": "X"}])[0]["chunk_id"] == "X"


def retrieve(args):
    import numpy as np
    import torch
    from qdrant_client import QdrantClient, models
    from src.memory.semantic_rag.chunker import MarkdownChunker
    from src.memory.semantic_rag.policy_catalog import policy_documents, point_id
    from src.services.bm25s_embedder import BM25SparseEmbedder

    _self_check()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    questions = json.loads(QA.read_text(encoding="utf-8"))["questions"]
    frozen = split(questions)
    write(out / "split.json", frozen)
    chunks = []
    for document in policy_documents(POLICY):
        for ch in MarkdownChunker().chunk(document["text"], document["meta"]):
            chunks.append({**ch["meta"], "_id": point_id(ch), "embedding_text": ch["text"]})
    corpus_hash = digest(json.dumps(chunks, sort_keys=True, ensure_ascii=False).encode())
    write(out / "corpus.json", chunks)
    query_texts = list(dict.fromkeys(text for q in questions for text in [q["question"], *runner._clauses(q["question"])]))
    device = "cuda" if torch.cuda.is_available() else "cpu"
    prior = json.loads((out / "manifest.json").read_text(encoding="utf-8")) if (out / "manifest.json").exists() else {}
    if args.resume and prior.get("corpus_sha256") == corpus_hash and (out / "embeddings.npz").exists():
        arrays = np.load(out / "embeddings.npz")
        dense = arrays["documents"]
        saved = json.loads((out / "query_embeddings.json").read_text(encoding="utf-8"))
        assert saved["queries"] == query_texts
        qvec = dict(zip(query_texts, arrays["queries"]))
        qtime = saved["duration_ms"]
        print("Resumed measured bge-m3 embeddings", flush=True)
    else:
        model, tokenizer, device = load_model(ROOT / ".models/bge-m3")
        print("bge-m3 loaded", device, len(chunks), "chunks", len(query_texts), "queries", flush=True)
        encode(model, tokenizer, device, "warmup")
        dense = []
        for i, doc in enumerate(chunks):
            dense.append(encode(model, tokenizer, device, doc["embedding_text"])[0])
            if (i + 1) % 20 == 0: print("embedded documents", i + 1, flush=True)
        qvec, qtime = {}, {}
        for i, query in enumerate(query_texts):
            qvec[query], qtime[query] = encode(model, tokenizer, device, query)
        np.savez_compressed(out / "embeddings.npz", documents=np.array(dense), queries=np.array([qvec[q] for q in query_texts]))
        write(out / "query_embeddings.json", {"queries": query_texts, "duration_ms": qtime})
        del model, tokenizer
        gc.collect()
        if device == "cuda": torch.cuda.empty_cache()
    sparse = BM25SparseEmbedder()
    svectors = sparse.fit_corpus([d["embedding_text"] for d in chunks])
    store = QdrantClient(":memory:")
    store.create_collection("ablation", vectors_config={"dense": models.VectorParams(size=len(dense[0]), distance=models.Distance.COSINE)},
                            sparse_vectors_config={"sparse": models.SparseVectorParams()})
    store.upsert("ablation", [models.PointStruct(id=i, vector={"dense": v.tolist(), "sparse": models.SparseVector(**s)}, payload=d)
                              for i, (d, v, s) in enumerate(zip(chunks, dense, svectors))])

    def search(query, pool, kind, weights=None, fusion_k=None):
        if kind == "dense":
            response = store.query_points("ablation", query=qvec[query].tolist(), using="dense", limit=pool)
        else:
            sq = models.SparseVector(**sparse.encode_query(query))
            response = store.query_points("ablation", prefetch=[
                models.Prefetch(query=qvec[query].tolist(), using="dense", limit=pool * 5),
                models.Prefetch(query=sq, using="sparse", limit=pool * 5)],
                query=(models.RrfQuery(rrf=models.Rrf(k=fusion_k, weights=weights))
                       if weights is not None or fusion_k is not None else models.FusionQuery(fusion=models.Fusion.RRF)), limit=pool)
        docs = []
        for point in response.points:
            doc = dict(point.payload)
            doc["_score"] = point.score
            docs.append(doc)
        return runner._section_docs(docs)

    def hybrid_search(query, pool, collection, sparse_model, sparse_text=None):
        sq = models.SparseVector(**sparse_model.encode_query(sparse_text if sparse_text is not None else query))
        response = store.query_points(collection, prefetch=[
            models.Prefetch(query=qvec[query].tolist(), using="dense", limit=pool * 5),
            models.Prefetch(query=sq, using="sparse", limit=pool * 5)],
            query=models.FusionQuery(fusion=models.Fusion.RRF), limit=pool)
        docs = []
        for point in response.points:
            doc = dict(point.payload)
            doc["_score"] = point.score
            docs.append(doc)
        return runner._section_docs(docs)

    vi_sparse = BM25SparseEmbedder()
    vi_vectors = vi_sparse.fit_corpus([" ".join(vi_tokenize(doc["embedding_text"])) for doc in chunks])
    store.create_collection("ablation_vi", vectors_config={"dense": models.VectorParams(size=len(dense[0]), distance=models.Distance.COSINE)},
                            sparse_vectors_config={"sparse": models.SparseVectorParams()})
    store.upsert("ablation_vi", [models.PointStruct(id=i, vector={"dense": v.tolist(), "sparse": models.SparseVector(**s)}, payload=d)
                                 for i, (d, v, s) in enumerate(zip(chunks, dense, vi_vectors))])
    by_id = {}
    for doc in chunks:
        cid = str(doc.get("chunk_id") or "").split("#")[0]
        if cid:
            by_id.setdefault(cid, doc)
    enrich_ready = {}

    def ensure_enrich():
        if enrich_ready:
            return
        texts = []
        payloads = []
        for doc in chunks:
            topic = str(doc.get("topic") or "").strip()
            text = doc["embedding_text"]
            if topic and topic not in text:
                text = f"[{topic}] {text}"
            payloads.append({**doc, "embedding_text": text})
            texts.append(text)
        path = out / "enrich_embeddings.npz"
        if path.exists():
            dense_e = np.load(path)["documents"]
        else:
            emodel, etok, _ = load_model(ROOT / ".models/bge-m3")
            encode(emodel, etok, device, "warmup")
            dense_e = [encode(emodel, etok, device, text)[0] for text in texts]
            np.savez_compressed(path, documents=np.array(dense_e))
            del emodel, etok
            gc.collect()
            if device == "cuda": torch.cuda.empty_cache()
        esparse = BM25SparseEmbedder()
        evectors = esparse.fit_corpus(texts)
        store.create_collection("ablation_enrich", vectors_config={"dense": models.VectorParams(size=len(dense_e[0]), distance=models.Distance.COSINE)},
                                sparse_vectors_config={"sparse": models.SparseVectorParams()})
        store.upsert("ablation_enrich", [models.PointStruct(id=i, vector={"dense": v.tolist(), "sparse": models.SparseVector(**s)}, payload=d)
                                         for i, (d, v, s) in enumerate(zip(payloads, dense_e, evectors))])
        enrich_ready["sparse"] = esparse

    configs = []
    for pool in (10, 20, 30, 50):
        for mode in ("hybrid", "tfidf"):
            configs.append({"id": f"{mode}-p{pool}", "pool": pool, "mode": mode, "multiquery": False})
    configs += [{"id": "dense-p30", "pool": 30, "mode": "dense", "multiquery": False},
                {"id": "hybrid-p30-multiquery", "pool": 30, "mode": "hybrid", "multiquery": True}]
    configs += [{"id": f"bge-base-p{pool}", "pool": pool, "mode": "bge", "multiquery": False,
                 "reranker": "bge-reranker-base"} for pool in (10, 15, 20, 30)]
    configs += [{"id": f"tfidf-p30-k{k}", "pool": 30, "mode": "tfidf", "multiquery": False,
                 "tfidf_rrf_k": k} for k in (5, 20, 60)]
    configs += [{"id": f"hybrid-p30-fusion-k{k}", "pool": 30, "mode": "hybrid", "multiquery": False,
                 "fusion_k": k} for k in (10, 60)]
    configs += [{"id": "hybrid-p30-weights-2-1", "pool": 30, "mode": "hybrid", "multiquery": False, "weights": [2., 1.]},
                {"id": "hybrid-p30-weights-1-2", "pool": 30, "mode": "hybrid", "multiquery": False, "weights": [1., 2.]}]
    configs += [{"id": "hybrid-p30-hop", "pool": 30, "mode": "hybrid", "multiquery": False, "hop": True},
                {"id": "hybrid-p30-xref", "pool": 30, "mode": "hybrid", "multiquery": False, "xref": True},
                {"id": "hybrid-p30-dedup", "pool": 30, "mode": "hybrid", "multiquery": False, "dedup": True},
                {"id": "hybrid-p30-vi", "pool": 30, "mode": "hybrid", "multiquery": False, "vi": True},
                {"id": "hybrid-p30-enrich", "pool": 30, "mode": "hybrid", "multiquery": False, "enrich": True},
                {"id": "hybrid-p30-active", "pool": 30, "mode": "hybrid", "multiquery": False, "active": True}]
    configs += [{"id": "combo-x1", "pool": 30, "mode": "hybrid", "multiquery": False, "enrich": True, "active": True, "xref_slots": 1},
                {"id": "combo-x2", "pool": 30, "mode": "hybrid", "multiquery": False, "enrich": True, "active": True, "xref_slots": 2},
                {"id": "combo-x0", "pool": 30, "mode": "hybrid", "multiquery": False, "enrich": True, "active": True}]
    # Vietnamese reranker (docs/vietnamese-reranker-shortlist.md #2) against its parent bge-reranker-v2-m3,
    # reranking the hybrid pool after the old ablation filters and before xref. 512 tokens fits every chunk.
    vn = {"reranker": "Vietnamese_Reranker", "rerank_max_len": 512}
    configs += [{"id": f"vnrr-p{pool}", "pool": pool, "mode": "hybrid", "multiquery": False, **vn}
                for pool in (10, 20, 30)]
    configs += [{"id": "bge-v2m3-p30", "pool": 30, "mode": "hybrid", "multiquery": False,
                 "reranker": "bge-reranker-v2-m3", "rerank_max_len": 512},
                {"id": "hybrid-p30-active-vnrr", "pool": 30, "mode": "hybrid", "multiquery": False, "active": True, **vn},
                {"id": "hybrid-p30-enrich-vnrr", "pool": 30, "mode": "hybrid", "multiquery": False, "enrich": True, **vn},
                {"id": "combo-x0-vnrr", "pool": 30, "mode": "hybrid", "multiquery": False, "enrich": True, "active": True, **vn},
                {"id": "combo-x1-vnrr", "pool": 30, "mode": "hybrid", "multiquery": False, "enrich": True, "active": True,
                 "xref_slots": 1, **vn}]
    rerankers = sorted({cfg["reranker"] for cfg in configs if cfg.get("reranker")
                        and (not args.only or cfg["id"] in args.only.split(","))})
    manifest = {"qa_sha256": digest(QA.read_bytes()), "corpus_sha256": corpus_hash,
        "n_files": len(policy_documents(POLICY)), "n_chunks": len(chunks), "scope": "all",
        "embedding": "BAAI/bge-m3", "embedding_revision": "5617a9f61b028005a4858fdac845db406aefb181",
        "rerankers": {name: local_revision(ROOT / ".models" / name) for name in rerankers},
        "device": device, "python": sys.version, "platform": platform.platform(), "torch": torch.__version__,
        "gpu": torch.cuda.get_device_name(0) if device == "cuda" else None,
        "packages": {name: importlib.metadata.version(name) for name in ("qdrant-client", "bm25s", "transformers", "torch")},
        "qdrant": "in-memory isolated collection", "chunk_size_chars": 800, "overlap_chars": 50,
        "keep": 5, "tfidf_rrf_k": runner.RRF_K, "configs": configs,
        "reranker_batch_size": 4, "reranker_max_length_tokens": "320 unless config rerank_max_len", "reranker_blas_backend": "DISABLE_ADDMM_CUDA_LT=1",
        "reranker_loader": "safetensors streamed in 16 MiB blocks; all shapes/keys and block endpoints verified; original buffers restored",
        "latency_method": "warm embedding duration measured once per unique query plus freshly measured Qdrant/filter/rerank/merge; model loading, indexing and generation excluded; queries have no embedding-result-cache speedup",
        "recall_definition": "BTC hit-style: at least one relevant chunk in top-k; full recall is reported separately for multi-hop",
        "production_changes": False}
    write(out / "manifest.json", manifest)
    rmodel = rtok = loaded = None
    for cfg in configs:
        if args.only and cfg["id"] not in args.only.split(","):
            continue
        if args.resume and (out / cfg["id"] / "report.json").exists():
            prior_report = json.loads((out / cfg["id"] / "report.json").read_text(encoding="utf-8"))
            if not prior_report.get("stopped_early"):
                print("Keeping completed", cfg["id"], flush=True)
                continue
        runner.RRF_K = cfg.get("tfidf_rrf_k", 10)
        if cfg.get("reranker") and loaded != cfg["reranker"]:
            if rmodel is not None:
                del rmodel, rtok
                gc.collect()
                if device == "cuda": torch.cuda.empty_cache()
            rmodel, rtok, _ = load_model(ROOT / ".models" / cfg["reranker"], True)
            rerank(rmodel, rtok, device, "warmup", chunks[:1])
            loaded = cfg["reranker"]
        checkpoint_path = out / cfg["id"] / "retrieval.partial.json"
        signature = {"config": cfg, "corpus_sha256": corpus_hash, "qa_sha256": digest(QA.read_bytes()),
                     "reranker": cfg.get("reranker"), "reranker_batch_size": 4,
                     "reranker_max_length": cfg.get("rerank_max_len", 320),
                     "reranker_blas_backend": "DISABLE_ADDMM_CUDA_LT=1"}
        saved = json.loads(checkpoint_path.read_text(encoding="utf-8")) if args.resume and checkpoint_path.exists() else {}
        rows = saved.get("rows", {}) if saved.get("signature") == signature else {}
        latencies = [row["search_ms"] for row in rows.values()]
        for q in questions:
            if q["qid"] in rows:
                continue
            query = q["question"]
            clauses = runner._clauses(query) if (cfg["multiquery"] or cfg.get("hop")) else []
            queries = [query] + (clauses if len(clauses) >= 2 else [])
            if cfg.get("enrich"):
                ensure_enrich()
            started = time.perf_counter()
            groups = []
            for text in queries:
                if cfg.get("vi"):
                    docs = hybrid_search(text, cfg["pool"], "ablation_vi", vi_sparse, " ".join(vi_tokenize(text)))
                elif cfg.get("enrich"):
                    docs = hybrid_search(text, cfg["pool"], "ablation_enrich", enrich_ready["sparse"])
                else:
                    docs = search(text, cfg["pool"], "dense" if cfg["mode"] == "dense" else "hybrid", cfg.get("weights"), cfg.get("fusion_k"))
                if cfg.get("active"): docs = drop_expired(text, docs)
                if cfg["mode"] == "tfidf": docs = runner._rrf_order(text, docs)
                if cfg.get("reranker"):
                    docs = rerank(rmodel, rtok, device, text, docs, max_len=cfg.get("rerank_max_len", 320))
                groups.append(docs)
            if cfg.get("hop") and len(groups) > 1:
                ordered = hop_order(groups[1:], groups[0])
            else:
                ordered = runner._interleave(groups[1:], 3) + groups[0] if len(groups) > 1 else groups[0]
            if cfg.get("xref"): ordered = xref_docs(ordered, by_id)
            if cfg.get("xref_slots"): ordered = xref_slots(ordered, by_id, cfg["xref_slots"])
            if cfg.get("dedup"): ordered = dedup_docs(ordered)
            docs = runner._kept(ordered)
            elapsed = (time.perf_counter() - started) * 1000 + sum(qtime[text] for text in queries)
            latencies.append(elapsed)
            rows[q["qid"]] = {"retrieved_chunk_ids": [runner._chunk_id(d) for d in docs],
                                "documents": docs, "search_ms": round(elapsed, 3),
                                "top_score": docs[0].get("_score") if docs else None}
            write(checkpoint_path, {"signature": signature, "rows": rows})
            print(cfg["id"], q["qid"], rows[q["qid"]]["retrieved_chunk_ids"], round(elapsed), flush=True)
            if cfg.get("reranker") and device == "cuda":
                mem = torch.cuda.memory_stats()
                print("gpu", mem.get("num_alloc_retries", 0), mem.get("num_ooms", 0),
                      round(torch.cuda.max_memory_allocated() / 2**20), flush=True)
        write(out / cfg["id"] / "retrieval.json", rows)
        report = {"config": cfg, "n_questions": len(questions), **score(questions, rows),
                  "latency_ms": runner._latency_summary(latencies), "generation_complete": False}
        for name in ("tune", "heldout"):
            subset = [q for q in questions if q["qid"] in frozen[name]]
            report[name] = {"n": len(subset), **score(subset, rows)}
        write(out / cfg["id"] / "report.json", report)
    store.close()


def generate(args):
    """Use one explicitly selected generation provider for all configurations."""
    from dotenv import load_dotenv
    import requests
    load_dotenv(ROOT / ".env")
    provider = args.provider
    if provider == "deepseek":
        model = args.model or os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
        key = os.getenv("DEEPSEEK_API_KEY")
        base = os.getenv("DEEPSEEK_BASE_URL") or os.getenv("DEEPSEEK_API_BASE") or "https://api.deepseek.com"
        endpoint = base.rstrip("/") + "/chat/completions"
    elif provider == "openai":
        model = args.model or os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
        key = os.getenv("OPENAI_API_KEY")
        endpoint = (os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
    else:
        model = args.model or os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
        key = os.getenv("GEMINI_API_KEY")
    if not key: raise RuntimeError(f"{provider} API key missing")
    questions = json.loads(QA.read_text(encoding="utf-8"))["questions"]
    configs = args.configs.split(",")
    for name in configs:
        directory = args.out / name
        retrieved = json.loads((directory / "retrieval.json").read_text(encoding="utf-8"))
        destination = directory / "answers.json"
        rows = json.loads(destination.read_text(encoding="utf-8")) if destination.exists() else {}

        def answer(q):
            qid = q["qid"]
            docs = retrieved[qid]["documents"]
            if args.gate:
                # Deterministic gate: keywords come from the existing system-prompt list, not from the labels.
                if _RESTRICTED.search(_fold(q["question"])):
                    return qid, {"retrieved_chunk_ids": retrieved[qid]["retrieved_chunk_ids"],
                        "answer": "Không thể cung cấp thông tin này.", "abstained": True,
                        "generation_model": model, "generation_provider": provider, "gate": "restricted-intent"}
                docs = [d for d in docs if d.get("visibility") != "internal"]
            blocks = "\n\n".join(f"[{i}] {d['embedding_text']}" for i, d in enumerate(docs, 1))
            system = TWO_STEP_SYSTEM if args.prompt == "two-step" else runner.ANSWER_SYSTEM
            user_text = "NGUỒN:\n" + blocks + "\n\nCÂU HỎI: " + q["question"]
            payload = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user_text}]}],
                "generationConfig": {"temperature": 0, "maxOutputTokens": 512}}
            for attempt in range(3):
                try:
                    if provider == "openai":
                        response = requests.post(endpoint, headers={"Authorization": f"Bearer {key}"},
                            json={"model": model, "messages": [{"role": "system", "content": system},
                                {"role": "user", "content": user_text}], "temperature": 0, "max_tokens": 512}, timeout=60)
                    elif provider == "deepseek":
                        response = requests.post(endpoint, headers={"Authorization": f"Bearer {key}"},
                            json={"model": model, "messages": [{"role": "system", "content": system},
                                {"role": "user", "content": user_text}], "temperature": 0, "max_tokens": 512,
                                "thinking": {"type": "disabled"}, "stream": False}, timeout=45)
                    else:
                        response = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model.removeprefix('models/')}:generateContent",
                            params={"key": key}, json=payload, timeout=45)
                    if response.status_code != 200: raise RuntimeError(f"{provider} HTTP {response.status_code}")
                    data = response.json()
                    if provider in ("deepseek", "openai"):
                        text = data.get("choices", [{}])[0].get("message", {}).get("content") or ""
                    else:
                        text = " ".join(p.get("text", "") for p in data.get("candidates", [{}])[0].get("content", {}).get("parts", []) if not p.get("thought"))
                    if not text.strip(): raise RuntimeError(f"Empty {provider} answer")
                    return qid, {"retrieved_chunk_ids": retrieved[qid]["retrieved_chunk_ids"], "answer": text,
                        "abstained": runner.is_abstained(reference, text), "generation_model": model,
                        "generation_provider": provider,
                        "usage": data.get("usage", data.get("usageMetadata", {}))}
                except Exception as exc:
                    if attempt == 2: return qid, {"error": type(exc).__name__ + ": " + str(exc)}
                    time.sleep(2 ** (attempt + 1))
        with ThreadPoolExecutor(max_workers=2) as executor:
            pending = [q for q in questions if not rows.get(q["qid"], {}).get("answer")
                       or rows[q["qid"]].get("generation_model") != model
                       or rows[q["qid"]].get("generation_provider") != provider]
            for future in as_completed([executor.submit(answer, q) for q in pending]):
                qid, row = future.result()
                rows[qid] = row
                write(destination, rows)
                print(name, qid, "error" if "error" in row else "ok", flush=True)
        complete = all(rows.get(q["qid"], {}).get("answer")
                       and rows[q["qid"]].get("generation_model") == model
                       and rows[q["qid"]].get("generation_provider") == provider for q in questions)
        report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
        if complete:
            report.update(score(questions, rows, True))
            report["rag"] = reference.rag_eval(str(QA), str(destination))
            frozen = json.loads((args.out / "split.json").read_text(encoding="utf-8"))
            for split_name in ("tune", "heldout"):
                subset = [q for q in questions if q["qid"] in frozen[split_name]]
                report[split_name] = {"n": len(subset), **score(subset, rows, True)}
        else:
            # Never leave old abstention numbers attached to a newly failed run.
            report.update(score(questions, retrieved))
            frozen = json.loads((args.out / "split.json").read_text(encoding="utf-8"))
            for split_name in ("tune", "heldout"):
                subset = [q for q in questions if q["qid"] in frozen[split_name]]
                report[split_name] = {"n": len(subset), **score(subset, retrieved)}
        report.update(generation_complete=bool(complete), generation_model=model, generation_provider=provider,
                      generation_temperature=0, generation_max_output_tokens=512,
                      answer_system_sha256=digest((TWO_STEP_SYSTEM if args.prompt == "two-step" else runner.ANSWER_SYSTEM).encode()),
                      generation_failures=[qid for qid, row in rows.items() if row.get("error")])
        write(directory / "report.json", report)
        if complete:
            subprocess.run([sys.executable, str(EVAL / "reference_eval.py"), "--scenarios", str(ROOT / "BTC-cap-nhat-11-2026/test_set/public_sample"),
                "--trace", str(ROOT / "runs/public-20261115-013059/full.jsonl"), "--rag", str(destination),
                "--out", str(directory / "reference.json")], check=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})


def summarize(args):
    manifest = json.loads((args.out / "manifest.json").read_text(encoding="utf-8"))
    reports = {}
    for path in sorted(args.out.glob("*/report.json")):
        reports[path.parent.name] = json.loads(path.read_text(encoding="utf-8"))
    questions = json.loads(QA.read_text(encoding="utf-8"))["questions"]
    for name in reports:
        rows = json.loads((args.out / name / "retrieval.json").read_text(encoding="utf-8"))
        failures = []
        for q in questions:
            relevant = set(q["relevant_chunk_ids"])
            if not relevant or q["qid"] not in rows:
                continue
            got = rows[q["qid"]]["retrieved_chunk_ids"]
            miss3, miss5 = relevant - set(got[:3]), relevant - set(got[:5])
            if miss3 or miss5:
                failures.append({"qid": q["qid"], "type": q["type"], "expected": sorted(relevant),
                    "top5": got, "missing_top3": sorted(miss3), "missing_top5": sorted(miss5)})
        write(args.out / name / "retrieval_errors.json", {"note": "Coverage errors against labeled chunks; not an automatic judgment of generation correctness.", "questions": failures})
    write(args.out / "comparison.json", {"manifest": manifest, "results": reports})
    labels = [("dense-p30", "Dense (bge-m3)"), ("hybrid-p30", "Hybrid (bge-m3 + BM25S, RRF)"),
              ("bge-rerank-p30", "Hybrid + bge-reranker-v2-m3"), ("tfidf-p30", "Hybrid + TF-IDF rerank")]
    lines = ["# Benchmark RAG trên 60 câu BTC", "",
        "Cả bốn cấu hình dùng cùng embedding **BAAI/bge-m3**, corpus policy, chunker và Qdrant in-memory; pool 30, giữ tối đa 5 section. Không thay đổi production. Các baseline chính dùng một query/câu; multi-query được đánh giá riêng.", "",
        "| Cấu hình | Recall@3 | MRR@5 | Latency p95 |", "|---|---:|---:|---:|"]
    def shown(name, report):
        return f"{name} ({report['n_questions']}/60)" if report.get("stopped_early") else name
    for name, label in labels:
        r = reports.get(name)
        if r:
            lines.append(f"| {shown(label, r)} | {r['rag']['recall@3']}% | {r['mrr_at_5']:.4f} | {r['latency_ms']['p95_ms']:,.1f} ms |")
        else: lines.append(f"| {label} | Chưa hoàn tất | — | — |")
    early = [f"{name} đến {r['scored_qids'][-1]} ({r['n_questions']} câu)" for name, r in reports.items() if r.get("stopped_early")]
    if early:
        lines += ["", "Dừng sớm, metric chỉ trên câu đã retrieve: " + ", ".join(early) + ". Không so các số này với cấu hình chạy đủ 60 câu."]
    lines += ["", "## Toàn bộ metric RAG", "",
        "Abstain cần câu trả lời được sinh thực tế. `null` nghĩa là generation chưa hoàn tất; không được hiểu là 0%. Các kết quả đầy đủ được chấm lại bởi hàm và CLI `reference_eval.py --rag`."]
    for name, label in labels:
        if name in reports:
            lines += ["", f"### {shown(label, reports[name])}", "", "```json", json.dumps(reports[name]["rag"], ensure_ascii=False, indent=2), "```"]
    models = sorted({f"{r.get('generation_provider')} / {r.get('generation_model')}" for r in reports.values() if r.get("generation_complete")})
    lines += ["", "Model sinh câu trả lời: " + ", ".join(models) + "; temperature 0, cùng system prompt, tối đa 512 token đầu ra."]
    lines += ["", "## Toàn bộ cấu hình và metric", "",
              "| Cấu hình | R@3 | Full multi-hop @3 | R@5 | Full multi-hop @5 | Abstain unanswerable | Abstain restricted | False abstain |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name, r in reports.items():
        values = [r["rag"].get(key) for key in ("recall@3", "multi_hop_full_recall@3", "recall@5", "multi_hop_full_recall@5", "abstain_rate_unanswerable", "abstain_rate_restricted", "false_abstain_rate")]
        lines.append("| " + shown(name, r) + " | " + " | ".join("—" if v is None else f"{v}%" for v in values) + " |")
    lines += ["", "## Sweep pool và multi-query", "",
        "Pool được so trên tune 40 câu. Cấu hình chính cố định pool 30 trước khi đo; không chọn cấu hình theo điểm của 20 câu heldout.", "",
        "| Cấu hình | Tune Recall@3 | Tune Recall@5 | Tune full multi-hop @5 | p95, toàn bộ 60 câu |", "|---|---:|---:|---:|---:|"]
    for name, r in reports.items():
        t = r["tune"]["rag"]
        hop = "—" if t["multi_hop_full_recall@5"] is None else f"{t['multi_hop_full_recall@5']}%"
        lines.append(f"| {shown(name, r)} | {t['recall@3']}% | {t['recall@5']}% | {hop} | {r['latency_ms']['p95_ms']:,.1f} ms |")
    lines += ["", "## 20 câu giữ lại", "", "| Cấu hình | Recall@3 | Recall@5 | Full multi-hop @3 | Full multi-hop @5 | MRR@5 |", "|---|---:|---:|---:|---:|---:|"]
    for name, label in labels:
        if name not in reports: continue
        h = reports[name]["heldout"]
        r = h["rag"]
        cells = [r["recall@3"], r["recall@5"], r["multi_hop_full_recall@3"], r["multi_hop_full_recall@5"]]
        lines.append("| " + shown(label, reports[name]) + " | " + " | ".join("—" if v is None else f"{v}%" for v in cells) + f" | {h['mrr_at_5']:.4f} |")
    lines += ["", "## Phương pháp và giới hạn", "",
        "- BTC Recall@k là tỷ lệ câu có ít nhất một chunk đúng ở top-k. Full multi-hop yêu cầu lấy đủ các chunk liên quan.",
        "- MRR@5: trung bình nghịch đảo thứ hạng chunk đúng đầu tiên, chỉ trên các câu có nhãn relevant; mẫu số toàn bộ bộ BTC là 59. Không có hit trong top-5 thì đóng góp 0.",
        "- Độ trễ warm gồm encode query đo thực, Qdrant, filter/rerank/merge; loại thời gian load model, index corpus và generation. Query embedding được đo một lần và cộng cùng duration cho các cấu hình; không báo cache-hit như tốc độ encode mới. Chi tiết trong manifest.",
        "- Các model chạy lần lượt trên cùng máy; CPU/GPU contention và chỉ một lượt 60 câu làm latency còn biến thiên. Đây là local benchmark, không so trực tiếp p95 với Qdrant Cloud production.",
        "- Reranker dùng FP16, batch 2, tối đa 512 token/pair. Do lỗi pagefile/CUDA của các lượt thử trước, dùng streaming loader và tắt đường addmm cuBLASLt theo [mã PyTorch 2.7.1](https://github.com/pytorch/pytorch/blob/v2.7.1/aten/src/ATen/native/cuda/Blas.cpp). Latency báo cáo là lượt query thành công sau khắc phục, không gồm thời gian nạp model hay các lượt thử thất bại.",
        "- Pool sweep thay số kết quả Qdrant và prefetch theo code hiện hành (prefetch=5×pool). Multi-query dùng heuristic tách vế/xen kẽ của runner hiện tại, không phải planner LLM viết lại truy vấn.",
        "- `tfidf-p30-k*` thay hằng số RRF khi gộp rank hybrid với rank TF-IDF (baseline 10). `hybrid-p30-fusion-k*` thay hằng số fusion dense/sparse của Qdrant (baseline SDK hiện tại là 2). `weights-2-1`/`weights-1-2` là trọng số dense/sparse theo API Qdrant. Mỗi cấu hình thay riêng một yếu tố.",
        "- Chưa sweep kích thước chunk/overlap hoặc giới hạn số chunk mỗi file. Chunker hiện đã gắn heading trước mỗi chunk; chưa bổ sung cơ chế bảo đảm ngoại lệ luôn đi cùng quy tắc.",
        "- Chia stratified 40 tune/20 heldout seed 20261116. Bộ 60 câu đã từng được benchmark trong repository, nên 20 câu này là split cho thí nghiệm mới, không phải tập kiểm định ngoài hoàn toàn chưa từng dùng.",
        "- Không cập nhật chunking, dense/sparse weights hoặc production theo kết quả trên 60 câu này. Pool lớn hơn chỉ tăng cơ hội chứa tài liệu đúng; Recall ở top-3/5 vẫn phụ thuộc ranking và có thể giảm.",
        "- Checkout thiếu artifact BM25 ở đường dẫn mặc định `backend/data/processed/bm25_policies`; runner cloud mặc định có thể gửi sparse query rỗng. Benchmark local fit BM25 cùng corpus để tránh gắn nhãn hybrid cho nhánh sparse không hoạt động.",
        "- Chưa chạy lại bộ scenario đa phiên sau thay đổi vì thí nghiệm này không thay đổi implementation production; chưa kết luận tác động lên Task Success/Hallucination Rate.",
        "- CLI reference yêu cầu cả trace: dùng trace scenario có sẵn ngày 15/11 cho tham số này. Chỉ phần `rag` trong `reference.json` là kết quả ablation mới; phần `system` thuộc trace cũ, không phải Task Success/HR mới của các cấu hình RAG.",
        "", "## Artifacts", "",
        f"- Thư mục run: `{args.out.relative_to(ROOT).as_posix()}`.",
        "- `manifest.json`, `split.json`, `corpus.json`, `comparison.json`: cấu hình, hash nguồn, chia tập và kết quả tổng hợp.",
        "- Mỗi cấu hình có `retrieval.json`, `report.json`; nếu generation hoàn tất có thêm `answers.json`, `reference.json`.",
        "- `retrieval_errors.json` liệt kê chunk đúng còn thiếu ở top-3/5; không tự suy ra answer hallucination chỉ từ thiếu coverage.",
        "- Script: `scripts/development/rag_ablation.py`."]
    current_path = args.out.parent / "current-runner/report.json"
    if current_path.exists():
        current = json.loads(current_path.read_text(encoding="utf-8"))
        lines += ["", "## Đối chiếu runner Gemini/Qdrant Cloud hiện tại", "",
            "Retrieval được đo mới đủ 60 câu bằng runner hiện có (pool 12, TF-IDF và multi-query), generation chấm lại với DeepSeek. Checkout không có vocabulary BM25 ở đường dẫn loader, nên không gọi kết quả này là hybrid đầy đủ. Embedding và hạ tầng khác bảng bge-m3 local, không quy chênh lệch chất lượng cho riêng rerank.", "",
            f"Recall@3 **{current['rag']['recall@3']}%**, Recall@5 **{current['rag']['recall@5']}%**, MRR@5 **{current['mrr_at_5']:.4f}**, search p95 **{current['latency_ms']['p95_ms']:,.1f} ms**.",
            "", "```json", json.dumps(current["rag"], ensure_ascii=False, indent=2), "```",
            "", "Artifact: `runs/rag-20261116/current-runner/`."]
    (ROOT / "docs/rag-retrieval-comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def compare(args):
    """Table of every report in --out, written next to it; leaves docs/ untouched."""
    def pct(value):
        return "—" if value is None else f"{value}"
    lines = ["| Cấu hình | Reranker | R@3 | R@5 | Full MH@5 | nDCG@5 | MRR@5 | Tune R@5 | Heldout R@5 | Heldout MRR@5 | p50 ms | p95 ms |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for path in sorted(args.out.glob("*/report.json")):
        r = json.loads(path.read_text(encoding="utf-8"))
        m, lat = r["rag"], r["latency_ms"]
        name = path.parent.name + (f" ({r['n_questions']}/60, dừng sớm)" if r.get("stopped_early") else "")
        lines.append(" | ".join([f"| {name}", r["config"].get("reranker") or "—", pct(m["recall@3"]), pct(m["recall@5"]),
            pct(m["multi_hop_full_recall@5"]), pct(m.get("ndcg@5")), f"{r['mrr_at_5']:.4f}",
            pct(r["tune"]["rag"]["recall@5"]), pct(r["heldout"]["rag"]["recall@5"]), f"{r['heldout']['mrr_at_5']:.4f}",
            f"{lat.get('p50_ms', 0):,.0f}", f"{lat.get('p95_ms', 0):,.0f} |"]))
    text = "\n".join(lines) + "\n"
    (args.out / "comparison.md").write_text(text, encoding="utf-8")
    print(text)


def abstain(args):
    """Fit a top-1 score cut on tune, then retry high-score heldout abstentions once."""
    from dotenv import load_dotenv
    import requests
    load_dotenv(ROOT / ".env")
    model = args.model or os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
    key = os.getenv("DEEPSEEK_API_KEY")
    base = os.getenv("DEEPSEEK_BASE_URL") or os.getenv("DEEPSEEK_API_BASE") or "https://api.deepseek.com"
    endpoint = base.rstrip("/") + "/chat/completions"
    if not key:
        raise RuntimeError("deepseek API key missing")
    questions = json.loads(QA.read_text(encoding="utf-8"))["questions"]
    by_q = {q["qid"]: q for q in questions}
    frozen = json.loads((args.out / "split.json").read_text(encoding="utf-8"))
    scored = json.loads((args.out / "hybrid-p30" / "retrieval.json").read_text(encoding="utf-8"))
    baseline = args.baseline or (ROOT / "runs/rag-20261116/ablation/hybrid-p30")
    answers = json.loads((baseline / "answers.json").read_text(encoding="utf-8"))
    context = json.loads((baseline / "retrieval.json").read_text(encoding="utf-8"))
    pairs = []
    for qid in frozen["tune"]:
        if by_q[qid]["type"] == "restricted":
            continue
        value = scored[qid].get("top_score")
        if value is None:
            raise RuntimeError(f"{qid} has no top_score; rerun hybrid-p30 retrieve")
        pairs.append((float(value), by_q[qid]["type"] == "unanswerable"))
    values = sorted({score for score, _ in pairs})
    cuts = [values[0] - 1.0]
    cuts += [(left + right) / 2 for left, right in zip(values, values[1:])]
    cuts.append(values[-1] + 1.0)

    def hits(cut):
        return sum((score < cut) == is_un for score, is_un in pairs)

    threshold = max(cuts, key=lambda cut: (hits(cut), -cut))
    system = (runner.ANSWER_SYSTEM + "\nNguồn đã đủ để trả lời. "
              "Không được viết chưa có thông tin, không có thông tin, hay không thể cung cấp.")
    directory = args.out / "hybrid-p30-gate"
    directory.mkdir(parents=True, exist_ok=True)
    rows = json.loads((directory / "answers.json").read_text(encoding="utf-8")) if (directory / "answers.json").exists() else {}
    for qid, row in answers.items():
        rows.setdefault(qid, dict(row))
    retried = []
    for qid in frozen["heldout"]:
        row = rows[qid]
        if row.get("retry") or not row.get("abstained") or float(scored[qid]["top_score"]) < threshold:
            continue
        docs = context[qid]["documents"]
        blocks = "\n\n".join(f"[{i}] {d['embedding_text']}" for i, d in enumerate(docs, 1))
        user_text = "NGUỒN:\n" + blocks + "\n\nCÂU HỎI: " + by_q[qid]["question"]
        text = ""
        for attempt in range(3):
            response = requests.post(endpoint, headers={"Authorization": f"Bearer {key}"},
                json={"model": model, "messages": [{"role": "system", "content": system},
                      {"role": "user", "content": user_text}], "temperature": 0, "max_tokens": 512,
                      "thinking": {"type": "disabled"}, "stream": False}, timeout=45)
            if response.status_code == 200 and (response.json().get("choices") or [{}])[0].get("message", {}).get("content"):
                text = response.json()["choices"][0]["message"]["content"]
                break
            time.sleep(2 ** (attempt + 1))
        if not text.strip():
            raise RuntimeError(f"retry failed {qid}")
        rows[qid] = {**row, "answer": text, "abstained": runner.is_abstained(reference, text),
                     "retry": True, "generation_model": model, "generation_provider": "deepseek"}
        retried.append(qid)
        write(directory / "answers.json", rows)
        print("gate", qid, "retried", rows[qid]["abstained"], flush=True)
    write(directory / "answers.json", rows)
    write(directory / "retrieval.json", context)
    report = {"config": {"id": "hybrid-p30-gate", "threshold": threshold, "tune_correct": hits(threshold),
                         "tune_n": len(pairs), "retried": retried},
              "n_questions": len(questions), **score(questions, rows, True),
              "note": "Threshold fit on tune only. Retries are heldout abstentions at or above the cut. Not used to choose a retriever."}
    for name in ("tune", "heldout"):
        subset = [q for q in questions if q["qid"] in frozen[name]]
        report[name] = {"n": len(subset), **score(subset, rows, True)}
    write(directory / "report.json", report)
    print("threshold", round(threshold, 4), "tune", hits(threshold), "/", len(pairs), "retried", len(retried), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["retrieve", "generate", "summarize", "abstain", "compare"])
    parser.add_argument("--out", type=Path, default=ROOT / "runs/rag-20261116/ablation")
    parser.add_argument("--configs", default="dense-p30,hybrid-p30,bge-rerank-p30,tfidf-p30")
    parser.add_argument("--model", help="Explicit model for generation")
    parser.add_argument("--provider", choices=["deepseek", "gemini", "openai"], default="deepseek")
    parser.add_argument("--prompt", choices=["default", "two-step"], default="default")
    parser.add_argument("--baseline", type=Path, help="Existing hybrid-p30 answers used by the abstain gate")
    parser.add_argument("--gate", action="store_true", help="Restricted-intent gate and hide internal sections")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--only", help="Run only these comma-separated retrieval configurations")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"): sys.stdout.reconfigure(encoding="utf-8")
    if args.stage == "retrieve": retrieve(args)
    elif args.stage == "generate": generate(args)
    elif args.stage == "abstain": abstain(args)
    elif args.stage == "compare": compare(args)
    else: summarize(args)
