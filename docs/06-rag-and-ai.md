# 6. RAG pipeline and AI services

## 6.1 Ingestion

```mermaid
flowchart TB
  U[Upload: type, signature, size, checksum] --> S[Private storage, job queued]
  S --> X[Extract with page numbers, detect headings, clean]
  X --> P{Personal data pattern?}
  P -->|yes| A[Held until an Admin confirms]
  P -->|no| K[Section-aware chunks]
  A --> K
  K --> E[Embed]
  E --> C[(Chroma vectors)]
  E --> M[(MySQL chunks)]
  C --> Q[Verify count and test lookup]
  M --> Q
  Q --> T[Switch current version in MySQL]
  T --> D[Delete old vectors]
```

- **Order is the safety property.** New vectors are verified, then `current_version_id` switches in MySQL, then old
  vectors are deleted. If deletion fails, old chunks still cannot be used because step 4 below rejects them.
- **Idempotent.** Vector ids are deterministic (`version:chunk:model:text hash`), so a retry
  skips what is already stored and never mistakes changed text for it.
- **Retries.** Transient faults retry with backoff. Corrupt or password-protected files fail at once with a clear reason.
- **Scanned PDFs.** Files with almost no extractable text fail with "needs OCR, not supported". They are never indexed empty.
- **DOCX and TXT** have no reliable page numbers; citations use the section heading. Pages are not invented.
- **Chunking.** Starts at 550 tokens with 80 overlap, counted with the embedding model's own tokenizer. Tables stay
  together where they fit.
- **Changing the embedding model** builds a new Chroma collection beside the old one, then switches.

## 6.2 Answering

| # | Step | Detail |
|---|---|---|
| 1 | Preprocess | Length limit, Unicode normalisation. Requests for personal records (my marks, my attendance, my dues) get a fixed reply pointing to the helpdesk. |
| 2 | Context | Follow-ups and Hinglish questions are rewritten into one complete English question. The rewrite is stored and used for search. Hinglish needs this because the reranker scores Roman-script Hindi near zero. The answer stays in the student's language. |
| 3 | Retrieve | Semantic top 30 (Chroma, filtered to the versions this user may read today, taken from MySQL) and keyword top 30 (MySQL FULLTEXT), merged by Reciprocal Rank Fusion. |
| 4 | **Authorise** | Every candidate is re-read from MySQL: document active, version current and completed, effective today, policy allows this user. Chroma's filter is an optimisation; this is the control. |
| 5 | Rerank | Cross-Encoder over the top 20, keep up to 5. |
| 6 | Evidence gate | Best score below a threshold: abstain **without calling the LLM** for an answer. The threshold is calibrated on the evaluation set. |
| 7 | Generate | Structured output: `answerable`, `citations[]`, `reply`, in that order. Evidence passages are numbered and delimited. |
| 8 | Validate | Schema valid; every citation refers to a supplied passage; at least one citation; every number, date and amount in the answer appears in a cited passage. One retry, then abstain. |
| 9 | Save | Answer, source snapshots, model, timings, outcome. |

**Outcomes:** `answered`, `insufficient_evidence`, `personal_data`, `failed`. These drive the RAG reports directly.

**Conflicting documents:** expired versions are excluded by effective dates. When two current documents disagree, the
answer must present both with their dates. Such cases are in the evaluation set.

**Limit of validation:** step 8 catches invented figures and citations. It does not prove that every sentence is a
faithful paraphrase; faithfulness is measured in evaluation and sampled by human review.

## 6.3 LLM service

- One interface: `generate(purpose, messages, schema) -> validated result | typed error`. An Ollama implementation, plus
  a fake used only in automated tests.
- The JSON schema is sent through Ollama's structured output option and validated again with Pydantic.
- Context size is set explicitly (start 8,192). Ollama otherwise applies its own default and can drop the start of a
  long prompt without an error.
- Timeouts, one retry on transient errors, and a circuit breaker so a dead host fails fast.
- The model has no tools and no database access. Its output is data that a service may store as a suggestion.
- Model self-reported confidence is neither requested nor displayed.

**Query analysis** receives only the subject and description, not the student's profile. Students may still type personal
details into the text, which is one reason inference stays on controlled infrastructure. Categories are given as a closed
list of active ids; priority and sentiment are closed sets. An unknown value fails validation, and the query stays Pending
for Admin.

**Prompt injection:** evidence and student text are marked as untrusted, the model has nothing to act with, access control
runs before the model, and output is escaped with a small formatting allow-list (no raw HTML, no links). Injection patterns
in uploads are flagged to Admin, and sentences that give orders to the assistant are removed from a passage before the
model reads it, even if Admin confirmed the file. In testing, the 4B model obeyed such a sentence when only told not to.
Residual risk: an order in unusual wording can get through, so upload is limited to Admin.

## 6.4 Candidate models (chosen by evaluation, not by reputation)

| Role | Development (6 GB GPU) | Production candidates |
|---|---|---|
| LLM | Qwen3 4B Instruct 2507, 4-bit (Apache 2.0) | Qwen3 8B or 14B |
| Embeddings | bge-m3, on CPU | bge-m3 on GPU |
| Reranker | bge-reranker-v2-m3, on CPU, fewer candidates | Same, on GPU |

Newer models and all licences are checked before selection. Some popular small models (Qwen2.5 3B, for example) do not
permit commercial use.

## 6.5 Evaluation

- At least 150 questions: direct, follow-up, multi-document, ambiguous, unanswerable, outdated, conflicting, injection,
  personal-data. Split into tuning and held-out sets.
- Hindi and Hinglish are separate sets with separate results. Hindi is enabled only if it passes on its own. MySQL keyword
  search on Devanagari is tested specifically.
- Retrieval: Recall@5, MRR, nDCG@5. Answers: citation correctness, faithfulness, relevance, abstention accuracy,
  hallucination rate. Latency: p50 and p95 for retrieval and generation.
- Faithfulness and relevance are judged by a person on the held-out set. The local model may pre-sort but does not grade itself.

Proposed release targets, for client agreement:

| Measure | Target |
|---|---|
| Recall@5 | at least 0.90 |
| Citation correctness | at least 0.95 |
| Correct abstention on unanswerable questions | at least 0.95 |
| Hallucinated official facts | 0 in the held-out set |
| Unauthorised passages retrieved | 0, enforced by automated tests |

If a target is missed, the result is reported as missed.
