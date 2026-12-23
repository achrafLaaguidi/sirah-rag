# Real corpus and live validation workflow

## Current acquisition state

The eight candidate records are preserved in
[`data/sources/source_catalog.yaml`](../data/sources/source_catalog.yaml).
Their Turath pages list direct PDF files; one volume-1 PDF link per source is
recorded in each source's `acquisition` object. All eight file hosts returned
HTTP 403 to read-only HEAD checks from this environment on 2026-12-23. No
download was attempted after the 403, no access restriction was bypassed, and
no source file or edition match was verified. Each source remains
`copyright_status: not_verified`, `verification_status: partially_verified`,
and `download_status: requires_manual_access`.

| Source ID | Discovery page | Direct volume-1 PDF | Acquisition result |
|---|---|---|---|
| `ibn_hisham_sirah` | [Turath record](https://turath.io/book/23833) | [PDF](https://files.turath.io/pdf/shamela/01_30626.pdf) | `requires_manual_access` (HTTP 403; not downloaded) |
| `ibn_sad_tabaqat` | [Turath record](https://turath.io/book/146) | [PDF](https://files.turath.io/pdf//tisaadkhnj/tisaad01.pdf) | `requires_manual_access` (HTTP 403; not downloaded) |
| `al_tabari_history` | [Turath record](https://turath.io/book/9783) | [PDF](https://files.turath.io/pdf/%D8%A7%D9%84%D8%AA%D8%A7%D8%B1%D9%8A%D8%AE/%D8%AA%D8%A7%D8%B1%D9%8A%D8%AE%20%D8%A7%D9%84%D8%B7%D8%A8%D8%B1%D9%8A%20%D8%AA%D8%A7%D8%B1%D9%8A%D8%AE%20%D8%A7%D9%84%D8%B1%D8%B3%D9%84%20%D9%88%D8%A7%D9%84%D9%85%D9%84%D9%88%D9%83%20-%20%D8%B7%20%D8%A7%D9%84%D9%85%D8%B9%D8%A7%D8%B1%D9%81%201-11/trm01.pdf) | `requires_manual_access` (HTTP 403; not downloaded) |
| `ibn_kathir_al_bidaya` | [Turath record](https://turath.io/book/4445) | [PDF](https://files.turath.io/pdf/shamela/bn01.pdf) | `requires_manual_access` (HTTP 403; not downloaded) |
| `ibn_al_qayyim_zad_al_maad` | [Turath record](https://turath.io/book/21713) | [PDF](https://files.turath.io/pdf/%D9%83%D8%AA%D8%A8%20%D8%A7%D8%A8%D9%86%20%D8%A7%D9%84%D9%82%D9%8A%D9%85/%D8%B2%D8%A7%D8%AF%20%D8%A7%D9%84%D9%85%D8%B9%D8%A7%D8%AF%20%D9%81%D9%8A%20%D9%87%D8%AF%D9%8A%20%D8%AE%D9%8A%D8%B1%20%D8%A7%D9%84%D8%B9%D8%A8%D8%A7%D8%AF%20-%20%D8%A7%D8%A8%D9%86%20%D8%A7%D9%84%D9%82%D9%8A%D9%85%20-%20%D8%AA%20%D8%A7%D9%84%D8%A3%D8%B1%D9%86%D8%A7%D8%A4%D9%88%D8%B7%20%20-%20%D8%B7%20%D8%A7%D9%84%D8%B1%D8%B3%D8%A7%D9%84%D8%A9%201-6%20%D8%BA%D9%8A%D8%B1%20%D9%85%D9%84%D9%88%D9%86/01_37672.pdf) | `requires_manual_access` (HTTP 403; not downloaded) |
| `sahih_al_bukhari` | [Turath record](https://turath.io/book/1681) | [PDF](https://files.turath.io/pdf//bksultanya/01_54495.pdf) | `requires_manual_access` (HTTP 403; not downloaded) |
| `sahih_muslim` | [Turath record](https://turath.io/book/711) | [PDF](https://files.turath.io/pdf//shmslmtawq/01_133864.pdf) | `requires_manual_access` (HTTP 403; not downloaded) |
| `al_bayhaqi_dalail_al_nubuwwa` | [Turath record](https://turath.io/book/7478) | [PDF](https://files.turath.io/pdf/shamela/01_100511.pdf) | `requires_manual_access` (HTTP 403; not downloaded) |

These are only volume-1 links from multi-volume works, not full-book downloads.
Internet Archive search results were not used because a candidate record alone
did not establish an exact edition and permission for reuse. Rights must be
verified for the particular edition, annotations, scan, and intended use.

### Alternative-library discovery

I also checked Internet Archive records for alternatives. These are discovery
leads, not approved sources: a record-level `licenseurl` is an uploader's
license assertion and does not by itself establish the uploader's authority,
the exact edition, full-volume coverage, or permission for the planned
processing and derived artifacts. No alternative files were downloaded.

| Source ID | Candidate record and observed facts | Why not acquired |
|---|---|---|
| `ibn_hisham_sirah` | [IA record `asseirah`](https://archive.org/details/asseirah) describes the Muhammad Muhyi al-Din Abd al-Hamid edition, Cairo 1356 AH / 1937 CE. | Catalog lists a different 1955 edition; the IA record has no rights/license statement establishing reuse permission for the scan or annotations. |
| `ibn_sad_tabaqat` | [IA record `Tabaqat0109`](https://archive.org/details/Tabaqat0109) identifies a single part of *al-Tabaqat al-Kubra* and lists CC BY-NC-ND 4.0. | One part is not the full work; edition details are insufficient, and the license's limits on distributing adaptations have not been assessed for the planned derived artifacts. |
| `al_tabari_history` | [IA record `9_20-2507`](https://archive.org/details/9_20-2507) is titled as a complete *Tarikh al-Tabari* and lists CC BY-NC-ND 4.0. | Exact edition and complete file/volume correspondence were not verified; the license's limits on distributing adaptations have not been assessed for the planned derived artifacts. |
| `ibn_kathir_al_bidaya` | [IA record `AlBedayaWaAlNehaya0304`](https://archive.org/details/AlBedayaWaAlNehaya0304) identifies a 1932 edition, volumes 3–4, and lists CC BY-NC-ND 4.0. | Only two volumes are represented; edition-level permissions and the license's limits on distributing adaptations remain unverified. |
| `ibn_al_qayyim_zad_al_maad` | [IA record `05_20210716`](https://archive.org/details/05_20210716) describes a 1998, six-volume, third edition and lists CC BY-NC-ND 4.0. | Its recorded edition differs from the catalog's listed publication year; the license's limits on distributing adaptations have not been assessed for the planned derived artifacts. |
| `sahih_al_bukhari` | [IA record `aal572`](https://archive.org/details/aal572) describes a digitized manuscript held by the Academy of Arabic Language in Egypt, volume 3, under CC BY-NC-SA 4.0. | It is a manuscript rather than the cataloged printed edition and is only one volume; rights for the digital scan and the intended use need confirmation from the rights holder. |
| `sahih_muslim` | [IA record `aal584`](https://archive.org/details/aal584) describes a digitized manuscript held by the Academy of Arabic Language in Egypt, dated 1250 AH, under CC BY-NC-SA 4.0. | It is a manuscript rather than the cataloged printed edition; scan rights, full-volume coverage, and the license obligations for derived artifacts need confirmation. |
| `al_bayhaqi_dalail_al_nubuwwa` | [IA record `313Pdf220`](https://archive.org/details/313Pdf220) names *Dala'il al-Nubuwwa* by al-Bayhaqi and editor Abd al-Mu'ti Amin Qal'aji. | No license or rights statement, publication details, or exact-edition match were available in the record metadata. |

These leads do not change the catalog's conservative rights and download
statuses. In particular, access to a scan and a user-uploaded license field are
not treated as proof of permission to acquire or make the derivatives needed
for this RAG workflow.

## Rights-gated acquisition

The acquisition command consumes the existing catalog. It will not connect to
the network unless the source has an evidence-backed `copyright_status`, the
catalog `verification_status` is `rights_verified`, and
`acquisition.download_status` is `available`.

After confirming rights and ordinary host access, record the supporting
evidence in the private source manifest and update the catalog's rights and
acquisition fields. Then run one source at a time:

```sh
python scripts/validate_source_catalog.py
python scripts/acquire_sources.py --source-id ibn_hisham_sirah \
  --output-dir /path/to/private-data/raw/downloaded_books \
  --report /path/to/private-data/acquisition-report.json
```

The downloader supports cataloged HTTP(S) PDF/TXT URLs, bounded retries,
timeouts, resumable byte ranges, content-type and file-signature checks,
HTML-error detection, optional SHA-256 verification, duplicate reuse, and
no-overwrite behavior. An HTTP 403 is recorded as a failure; the tool does not
try alternate headers, cookies, or access workarounds. The report includes
local paths and checksums, so keep it in private storage. Do not commit raw
files or the report.

## Extraction, chunking, and indexing

Only after rights are cleared, prepare a document metadata JSON record matching
[`data/schemas/document.schema.json`](../data/schemas/document.schema.json).
Keep unknown volume/page/chapter details explicit; do not infer them from
book-level metadata.

```sh
python scripts/validate_metadata.py --type document /path/to/document.json
python scripts/run_ingestion_pipeline.py \
  --input /path/to/private-data/raw/downloaded_books/book-volume.pdf \
  --metadata /path/to/document.json \
  --max-chunk-chars 1800 \
  --overlap-chars 200
python scripts/inspect_corpus.py
```

The existing pipeline extracts searchable PDF pages or UTF-8 TXT, preserves
raw extraction JSON, normalizes NFC/whitespace conservatively, creates
deterministic chunks, generates lazy BGE-M3 vectors, and upserts metadata-rich
Qdrant points. It does not OCR scans, infer chapter headings, assess hadith
authenticity, or clear rights. `original_arabic_text` is the normalized chunk
text; the unmodified extracted page text is retained in the private raw
extraction artifact.

For model-heavy embedding, use Colab/Drive and install the optional embedding
extra in that environment, not standard CI:

```sh
python -m pip install -r requirements.txt
python -m pip install '.[embeddings]'
export SEERAH_DATA_DIR=/path/to/private-data
export SOURCE_CATALOG_PATH=/path/to/private-data/source_catalog.yaml
export EMBEDDING_DEVICE=cuda
export EMBEDDING_BATCH_SIZE=2
python scripts/run_ingestion_pipeline.py \
  --input /path/to/private-data/raw/downloaded_books/book-volume.pdf \
  --metadata /path/to/document.json
python scripts/inspect_corpus.py
```

Reduce the batch size or use CPU when the selected runtime lacks sufficient
memory. A collection dimension mismatch fails explicitly. Re-ingestion uses
stable chunk IDs for upserts; changed-document cleanup is not currently
implemented, so use a new versioned Qdrant collection when replacing a
document until reconciliation is added. Qdrant local storage, extracted text,
chunks, reports, and embeddings must remain in private/ignored storage.

## Real retrieval evaluation

`scripts/evaluate_retrieval.py` evaluates the configured BGE-M3/Qdrant index
against a human-reviewed dataset using Recall@K, Precision@K, MRR, and Hit
Rate@K. The dataset schema supports `ar`, `ary`, `fr`, and `en`. Do not fill in
relevant chunk IDs, expected locations, or human relevance labels until the
corresponding passage has been checked against the acquired edition. A
synthetic dataset is only a smoke test and is not real retrieval evaluation.

```sh
python scripts/evaluate_retrieval.py \
  --dataset /path/to/private-data/evaluation/verified-retrieval.json \
  --k 1 3 5 \
  --output /path/to/private-data/evaluation/retrieval-report.json
```

The repository currently has no human-verified real evaluation dataset; real
corpus metrics have not been measured.

## Colab LLM and FastAPI

[`notebooks/sirah_llm_inference.ipynb`](../notebooks/sirah_llm_inference.ipynb)
is an opt-in notebook for Qwen2.5-7B-Instruct, GPU diagnostics, optional 4-bit
NF4 loading, and a temporary Bearer-authenticated OpenAI-compatible endpoint.
It reads tokens from Colab Secrets, disables request access logs, and provides
health, invalid-token, and Arabic/Darija/French/English greeting smoke checks.
The notebook is a template and has not been run in Colab. Do not put keys in
cells, output, or Git. A temporary tunnel URL expires and must not be used as a
permanent public service.

The existing backend configuration names are `LLM_PROVIDER=remote`,
`LLM_API_URL` (base ending in `/v1`), `LLM_API_KEY`, `LLM_MODEL`,
`LLM_TIMEOUT`, `LLM_MAX_TOKENS`, `LLM_TEMPERATURE`, `LLM_MAX_RETRIES`, and
`LLM_RETRY_BACKOFF_SECONDS`. The backend appends `/chat/completions` and sends
the configured Bearer token. Set secrets only in local environment or secret
storage. The FastAPI API itself has no authentication; keep it loopback-only
unless an appropriate access-control layer is added.

## Opt-in end-to-end HTTP evaluation

Create a human-reviewed dataset conforming to
`data/evaluation/retrieval-evaluation.schema.json`. It must have
`dataset_type: human_verified`, unique question IDs, supported API language
codes, and only independently reviewed labels. No real questions or historical
ground truth are provided in this repository. For follow-up turns, assign the
same `conversation_group` and consecutive `turn_index` values starting at 1;
the live runner reuses the conversation ID returned by the prior turn and
deletes the conversation after its final turn.

With the real Qdrant index, remote model endpoint, and API running locally:

```sh
make run-api
python scripts/validate_live_api.py \
  --dataset /path/to/private-data/evaluation/verified-retrieval.json \
  --base-url http://127.0.0.1:8000 \
  --timeout 210 \
  --output /path/to/private-data/evaluation/live-api-report.json
```

This script makes real HTTP requests to loopback FastAPI; it has no mock
retrieval or LLM path and refuses non-local base URLs because the API is
unauthenticated. It records questions, answers, cited passages, IDs, response
status, latency, and conversation cleanup. The API exposes cited passages,
not every pre-generation candidate. Citation structure can be checked
mechanically, but answer support, source reliability, and historical accuracy
require human review.

## Verification state and limitations

At this phase's current checkpoint, 0 of 8 books were downloaded, 0 pages
extracted, 0 chunks and vectors generated, and no real retrieval metrics or
Colab inference results exist. The offline unit tests and synthetic evaluation
do not establish historical accuracy. Remaining prerequisites are lawful
access to rights-cleared exact editions, full-volume access (not only the
volume-1 links recorded so far), a human-reviewed real evaluation set, and an
authorized Colab runtime for actual GPU/model validation.
