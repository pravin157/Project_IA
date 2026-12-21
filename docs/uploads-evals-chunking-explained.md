# Uploads, evaluations and chunking, explained

This guide explains three pieces of work on the help-article knowledge base, in plain language:

1. [Uploading PDF, Word, CSV and Excel files, with OCR for scanned PDFs](#1-uploading-files)
2. [Evaluations: measuring how accurate search is](#2-evaluations)
3. [Comparing chunking strategies](#3-chunking-strategies)

The scores in this guide were measured on 21 December 2026. The test questions were written by an AI
and **have not been checked by a person yet**. Use the scores to compare options, not as proof of
real-world accuracy.

---

## The big picture: how search works

Every feature below builds on the same five steps:

1. **Articles.** Each help article is a Markdown file in `content/help-articles/`. These files are
   the source of truth.
2. **Chunks.** Each article is cut into small passages called *chunks*, about 100 words each.
   Search returns passages, not whole articles.
3. **Vectors.** A small AI model, **MiniLM**, turns every chunk into a list of 384 numbers called a
   *vector* or *embedding*. Passages with similar meaning get similar numbers. MiniLM runs on this
   computer, so no text is sent anywhere.
4. **Storage.** The vectors are stored in PostgreSQL with the pgvector extension.
5. **Search.** A question is turned into a vector the same way. The database returns the chunks with
   the closest vectors, and the website shows the articles they come from.

This is called **smart search** (or semantic search), because it matches meaning rather than exact
words. The site also has **keyword search**, which matches exact words.

### Words used in this guide

| Word | Meaning |
| --- | --- |
| Chunk | A short passage of an article. The unit that search finds. |
| Embedding / vector | The numbers a model gives a piece of text. Close numbers mean similar meaning. |
| Token | A piece of a word that the model counts. About 0.75 words on average. |
| OCR | Optical character recognition: reading text from a picture of a page. |
| Index | The stored chunks and vectors that search looks through. |
| Ingestion | The pipeline that turns article files into chunks and vectors (`kb/ingestion/pipeline.py`). |

---

## 1. Uploading files

**Goal:** turn a PDF, Word (DOCX), CSV or Excel file into a normal help article that appears on the
portal and in search.

**Before this task:** PDF and DOCX upload already worked, for PDFs with selectable text.
**Added in this task:** CSV, Excel (`.xlsx`, `.xlsm`) and OCR for scanned PDF pages.

### The upload journey, step by step

1. **Choose a file.** On `/dashboard/help-articles/upload` the user picks a file. The browser checks
   the extension and the size (at most 25 MB).
2. **Send it to the search service.** The website forwards the file to the local Python service
   (`kb/service.py`, port 8765). The two share a secret token, so nobody else can call the service.
3. **Check what the file really is.** The service looks at the file's actual content, not just its
   name (`check_file` in `kb/uploads/manager.py`). A text file renamed to `.xlsx` is refused. So
   are old `.xls` files and password-protected files.
4. **Read it in a separate process** (`run_isolated` in `kb/uploads/extract.py`). If a broken file
   crashes the reader, only that process ends and the service keeps running. Reading must finish
   within 3 minutes.
5. **Turn it into Markdown.** Each format has its own reader (described below). All of them produce
   the same building blocks: headings, paragraphs, list items, tables and images. These become
   Markdown.
6. **Save a draft.** The result is kept in `storage/uploads/` for up to 24 hours. The page shows a
   preview, any warnings, and a suggested title.
7. **Choose a title and folder.** The user can pick an existing folder or create a new one inside a
   section.
8. **Publish.** The service checks for duplicates, writes `<title>-manual_<id>.md` (plus its images)
   into the folder, and runs the **same ingestion pipeline** as for Freshdesk articles, for that one
   article. If indexing fails, the files are removed again, so a half-published article never stays
   behind.
9. **Delete (optional).** An uploaded article has a **Delete article** button. Its files move to
   `storage/sync-archive/`, so they can be recovered.

Nothing is ever sent to Freshdesk, and the Freshdesk sync never changes uploaded articles. Uploaded
articles have IDs starting with `manual_`.

### How each format is read

#### PDF (`kb/uploads/pdf_file.py`)

A PDF does not store "this is a heading" or "this is a table". It only stores letters at positions
on a page. So the reader works structure out:

- **Headings:** text that is larger or bolder than the normal body text.
- **Lists:** lines that start with a bullet or a number, plus their indentation.
- **Paragraphs:** lines close together belong together. A bigger gap starts a new paragraph.
- **Tables:** drawn grid lines show where the cells are.
- **Columns:** two-column pages are read left column first, then right.
- **Page clutter:** repeated headers, footers and page numbers are removed.
- **Images:** pictures are kept and shown in the article. Tiny decorations are skipped.

#### Scanned PDF pages and OCR (`kb/uploads/ocr.py`)

A scanned page is just a photo of paper: there is no text inside it.

**Spotting a scan.** A page counts as scanned when it has no readable text but has a picture, or
when it has very little text (under 15 words) and one picture covers at least half the page.

**Reading it:**

1. The page is turned into a grey image at 200 dpi.
2. **Table lines are erased.** The Windows OCR engine skips text inside boxed table cells, so the
   lines are removed first. Their positions are remembered, to tell table columns apart afterwards.
3. The image goes to the OCR engine, which returns each word and where it is.
4. **Clean-up:**
   - A tilted page is straightened, using the slope of the longest lines.
   - Numbers the engine split up are joined again, for example "1 1 0" back into "110" and
     "21 :30" into "21:30".
5. The recognised lines then go through the same steps as normal PDF text, so headings, lists and
   tables are detected the same way.
6. **The scan is kept.** The original page image is placed under the text as "Scan of page N", and
   the preview warns the user to check names and numbers.

**Which OCR engine:** the OCR built into Windows 10 and 11 (`Windows.Media.Ocr`), called through a
small PowerShell script (`kb/uploads/windows_ocr.ps1`). It runs on this computer, so it needs no API
key, no internet and costs nothing. If Tesseract (a free open-source OCR program) is installed, it
is used instead. The setting `KB_OCR_ENGINE` in `.env.kb` can be `auto`, `windows`, `tesseract` or
`off`.

**Limits:** up to 100 scanned pages per file. Only languages installed in Windows can be read
(English here). A Linux server has no Windows OCR, so it would need Tesseract.

#### Word, DOCX (`kb/uploads/docx_file.py`)

A DOCX file stores real structure, so this is the most reliable format. Headings, numbered and
bulleted lists, tables, links and pictures keep their place. Tracked changes are handled and hidden
text is left out. Before unpacking, the file is checked so that a "zip bomb" (a tiny file that
unpacks to gigabytes) is refused.

#### CSV (`kb/uploads/sheet_file.py`)

- **Encoding:** works out how the text is stored (UTF-8, UTF-16, or older Windows encodings, with a
  warning to check accents).
- **Separator:** works out whether values are separated by commas, semicolons, tabs or `|`.
- **Output:** the rows become a Markdown table.

#### Excel, XLSX (`kb/uploads/sheet_file.py`)

Read with Python's built-in tools, with no extra library:

- Each visible sheet becomes a heading plus its tables.
- Formulas show the value Excel saved. Macros are never run.
- Dates and percentages are shown as Excel displays them.
- Merged label cells are filled down, so every row keeps its label.
- Hidden sheets, rows and columns are left out, with a warning.
- Old `.xls` and binary `.xlsb` files are refused, with a message to save as `.xlsx`.

#### The column-name trick (CSV and Excel)

A long table is split into several chunks. Rows far down would then lose their column names, so
search would not know what "Asha" or "2027-03-11" means. To prevent that, a long table gets a heading
such as `Columns: Equipment ID, Equipment, Make, Location, Custodian, …`. The chunker copies headings into
every chunk, so every passage keeps the column names.

### Safety checks and limits

| Check | Limit or rule |
| --- | --- |
| File size | 25 MB |
| PDF pages | 300 (of which at most 100 scanned) |
| Spreadsheet size | 5,000 rows and 60 columns |
| Images per document | 400, and 200 MB in total |
| Reading time | 3 minutes |
| Article size | 2 MB of Markdown |
| Readable text | A document without readable text is refused |
| Same file uploaded twice | Refused, with a link to the existing article |
| Same text as an existing article | Refused |
| Very similar text (60 % or more of four-word sequences shared) | Warning only |
| Same title in the same folder | Refused |

### Checked results

Every format was run through the real reader:

| File | Time | Result |
| --- | --- | --- |
| PDF | 0.5 s | 5 headings, 1 table |
| Scanned PDF | 1.3 s | 1 page read by OCR, table kept, warning shown |
| Poor scan (tilted, blurred, noisy) | 1.5 s | One OCR slip: "Intervai" instead of "Interval" |
| DOCX | 0.4 s | 4 headings, 1 table |
| CSV | 0.3 s | 1 table with column names |
| XLSX | 0.3 s | 3 tables |

`.xls`, a fake `.xlsx` and a `.txt` file were all refused with a clear message.

---

## 2. Evaluations

**Goal:** a repeatable, honest number for "how often does search find the right answer?", so that
any change (a new model, new chunking, new articles) can be checked instead of guessed.

**Before this task:** the project already had a frozen set of test questions
(`benchmarks/eval_v1/`) and the scoring functions (`kb/evaluation/metrics.py`).
**Added in this task:** one command that scores the live search, a saved baseline with an automatic
alarm, a misspelling test, and a separate test for uploaded files.

### The test questions

- **Help-article questions** (`benchmarks/eval_v1/`): 176 questions, split into a *dev* half (90)
  and a *test* half (86). Only the dev half is used for day-to-day evaluation. The test half was used
  once, at the end of an earlier model comparison, and is kept untouched so it stays unbiased.
- Of the 90 dev questions, **78 have an answer** in the articles. The other 12 are deliberately off
  topic, to see what search does with them.
- **Each question records:**
  - which articles answer it, graded 2 (the main answer) or 1 (partly helpful);
  - the exact answer sentence (the *evidence*), so we can check whether the right **passage** was
    found, not just the right article;
  - a type (exact wording, paraphrase, how-to, natural question, typo, abbreviation, vague, hard
    negative).
- **Labels follow the articles.** Articles change over time, so before scoring, each question is
  matched with the current articles again (`refresh_cases` in `kb/evaluation/offline.py`):
  - answer sentences are found again in the current text;
  - removed articles are dropped from the labels.
  Today all 85 answer passages were still found.

### How a question is scored

For each question, search returns its best chunks. These are grouped by article, best first, and
compared with the labels.

| Score | Plain meaning | Example |
| --- | --- | --- |
| **Hit@1** | The first article is a right one. | 0.86 = right article first for 86 % of questions |
| **Hit@5** | A right article is somewhere in the top 5. | |
| **Recall@5** | Share of *all* right articles that appear in the top 5. | 2 right articles, 1 in top 5 = 0.5 |
| **MRR@10** | 1 ÷ position of the first right article. | First right article at position 2 = 0.5 |
| **nDCG@10** | Quality of the whole top-10 order. Very relevant articles near the top earn the most. 1.0 is perfect. | The main summary score |
| **Evidence@1** | The very first passage contains the answer sentence. | |
| **Evidence@5** | A passage containing the answer sentence is in the top 5. | |

Scores are averaged over all questions, from 0 (never) to 1 (always).

### Command 1: score the live search

```powershell
.venv\Scripts\python -m kb.cli evaluate            # score it
.venv\Scripts\python -m kb.cli evaluate --check    # also compare with the saved baseline
```

This switches the database connection to **read-only** first, so the test cannot change anything.
It then scores four set-ups on the same questions:

| Set-up | nDCG@10 | Hit@1 | Hit@5 | Evidence@5 |
| --- | --- | --- | --- | --- |
| Smart search, exactly as the website runs it | 0.916 | 0.859 | 0.987 | 0.731 |
| Smart search, exact (slower, checks every chunk) | 0.917 | 0.859 | 0.987 | 0.731 |
| Keyword search, for comparison | 0.706 | 0.564 | 0.808 | 0.513 |
| Smart search with misspelt questions | 0.688 | 0.538 | 0.795 | 0.564 |

- **Website vs exact.** The website uses a fast approximate index (HNSW). It scores almost the same
  as checking every chunk, so the shortcut costs almost nothing.
- **Misspellings are made automatically.** Two neighbouring letters are swapped in the two longest
  words ("approval" → "apporval"), the same way every time, so runs can be compared.
- **Search time:** about 20 ms per question.

**The baseline alarm.** `evaluate --save-baseline` stores today's scores in
`benchmarks/retrieval_baseline.json`. Later, `evaluate --check` exits with an error if:

- nDCG@10 drops by more than 0.02,
- Recall@5 drops by more than 0.03, or
- Evidence@5 drops by more than 0.04.

That turns accuracy into something a script can guard, for example after re-indexing.

### Command 2: score uploaded files

```powershell
.venv\Scripts\python -m kb.cli evaluate --uploads
```

1. **Five invented documents** (`benchmarks/uploads_v1/documents.json`): a crane inspection
   procedure, a cold-weather concreting guide, a night-noise notice, an equipment register and a
   material rate card.
2. **Real files are generated** from them: PDF, scanned PDF (page image at 200 dpi), poor scan
   (tilted, blurred, noisy, 130 dpi), DOCX, CSV and XLSX.
3. Each file goes through **the real upload reader**, exactly as a user's upload would.
4. The result is searched **together with all 385 real articles**, so it must compete with them.
5. **37 questions** about the documents are asked. Some documents come in several formats, so that
   makes 53 scored questions.
6. **Extra checks:**
   - **Answers extracted:** is every answer sentence still in the text after reading the file?
   - **OCR word accuracy:** how closely the OCR text matches the original text.
   - **CSV and Excel:** each is tested again *without* the column-name headings, to see whether that
     trick helps.

| Document (format) | nDCG@10 | Hit@5 | Evidence@5 | Answers extracted | OCR word accuracy |
| --- | --- | --- | --- | --- | --- |
| Crane inspection (PDF) | 1.000 | 1.000 | 1.000 | 8/8 | – |
| Crane inspection (scan) | 1.000 | 1.000 | 1.000 | 8/8 | 1.000 |
| Crane inspection (poor scan) | 1.000 | 1.000 | 1.000 | 8/8 | 0.996 |
| Cold-weather concreting (DOCX) | 0.804 | 0.857 | 0.857 | 7/7 | – |
| Noise notice (scan) | 1.000 | 1.000 | 1.000 | 6/6 | 1.000 |
| Equipment register (CSV) | 0.640 | 0.750 | 0.125 | 8/8 | – |
| Rate card (XLSX) | 1.000 | 1.000 | 1.000 | 8/8 | – |
| **All formats** | **0.920** | **0.943** | **0.849** | | |

What this shows:

- **Scans work.** OCR read the text almost perfectly, and search found every answer. These scans
  were also used while building the OCR step, so their scores are optimistic.
- **The CSV register is the weak spot.** Questions like "Who looks after EQ-057?" depend on an exact
  code. Smart search matches meaning, not codes. In a spot check, keyword search and hybrid search
  (keyword and smart search combined) both found the right article first.
- **The column-name trick** helped the Excel rate card (Evidence@5 0.875 → 1.000). For the CSV the
  result was mixed. With only 8 questions each, neither change is conclusive.

### How these tests run without touching the database

The chunking and upload tests need many variations of the index. Building each one in PostgreSQL
would be slow and would risk the live data. So they run **in memory** (`OfflineIndex` in
`kb/evaluation/offline.py`):

- the chunk vectors are held in a table of numbers;
- the closest ones are found with plain maths.

A test confirms this gives **exactly the same ranking** as an exact PostgreSQL search. Vectors are
saved in `storage/eval-cache/`, so text that has not changed is never embedded twice.

---

## 3. Chunking strategies

**Goal:** find out whether a different way of cutting articles into passages would make search
better.

**Why it matters:** search finds chunks, not articles.

- **Too big:** a chunk covers several topics and its vector becomes vague.
- **Too small:** a chunk loses context, for example a step without the heading that says what the
  steps are for.

### The current method: heading-aware (`hc-v1`, in `kb/content/chunker.py`)

1. The article is split into blocks: headings, paragraphs, single list items, table rows.
2. Blocks are added to a chunk until it reaches about **192 tokens** (about 145 words).
3. A new heading starts a new chunk, unless the current chunk is still tiny (under 48 tokens). Tiny
   sections are joined to the next one instead.
4. When a long section must be split, the next chunk repeats the last whole sentences or steps of the
   previous one, up to **32 tokens**. This *overlap* keeps context across the cut.
5. A block that is too long is split at sentence ends. Nothing is ever cut mid-sentence or dropped.
6. Before embedding, every chunk gets the **article title and its heading path** in front, for
   example "Purchase orders › Approval". So even a short step knows what it belongs to.

The name `hc-v1-t192-o32` means: heading-aware chunker, version 1, target 192 tokens, overlap 32.

### The five alternatives (`kb/content/strategies.py`)

| Strategy | How it cuts |
| --- | --- |
| `fixed-v1` | Every N tokens, ignoring headings and paragraphs. The simplest possible method. |
| `para-v1` | Whole paragraphs, list items and table rows, packed up to N tokens, even across headings. |
| `section-v1` | One chunk per heading section. Only very long sections are split. |
| `sentence-v1` | Small groups of whole sentences (64 tokens). |
| `semantic-v1` | Uses the AI model to cut where the topic changes: where neighbouring sentences differ most in meaning (the top 20 % of changes). |

All of them reuse the same building blocks as the current method, so titles, heading paths, links,
images and length limits behave the same. Only the cut points differ.

### How they were compared

```powershell
.venv\Scripts\python -m kb.cli compare-chunking
```

1. Every article is cut with each of **10 set-ups**: the 6 strategies, plus the current method at
   other sizes (128 and 96 tokens, and no overlap) and fixed-size at 96 tokens.
2. Each set of chunks is embedded with the **same model** (MiniLM), so only the chunking differs.
3. The same questions are scored for each set-up, in memory.
4. A fairness score was added: **Full@1000**. Reading results from the top, do we reach one passage
   that contains the **whole** answer within the first 1,000 tokens (about 750 words)? Bigger chunks
   naturally show more text, which flatters "answer in top 5". Full@1000 gives every set-up the same
   reading budget.
5. **Is a difference real?** Each set-up is compared with the current one, question by question. A
   statistical method (paired bootstrap, 2,000 resamples) gives a 95 % range for the difference.
   Only when that range excludes zero is the difference called significant (marked \*).

### Results (help-article questions)

| Set-up | Chunks | nDCG@10 | Answer passage in top 5 | Full answer in first 1,000 tokens |
| --- | --- | --- | --- | --- |
| `hc-v1-t192-o32` (current) | 2,338 | 0.915 | 0.731 | 0.846 |
| `hc-v1-t192-o0` (no overlap) | 2,303 | 0.910 | 0.731 | 0.846 |
| `hc-v1-t128-o16` | 2,994 | 0.910 | 0.692 | 0.872 |
| `hc-v1-t96-o16` | 3,721 | 0.901 | 0.692 | 0.859 |
| `section-v1-t192-o0` | 2,878 | 0.908 | 0.731 | 0.872 |
| `para-v1-t192-o32` | 1,545 | 0.905 | 0.885 \* | 0.885 |
| `fixed-v1-t192-o32` | 1,571 | 0.922 | 0.897 \* | 0.897 |
| `fixed-v1-t96-o16` | 3,073 | 0.914 | 0.744 | 0.846 |
| `sentence-v1-t64-o16` | 5,420 | 0.886 \* | 0.603 \* | 0.846 |
| `semantic-v1-t192-o0` | 2,579 | 0.903 | 0.641 | 0.769 |

### What the results mean

- **No strategy is clearly better than the current one.** On the fair score (last column), no
  difference is significant.
- **Paragraph and fixed-size look better on "answer in top 5"** (0.885 and 0.897 against 0.731).
  That is mostly because their chunks are about 60 % longer, so each one shows more text. With the
  same reading budget, the gain disappears.
- **Small sentence chunks are worse.** They lose context, and it shows in two significant drops.
- **Semantic cutting brings no benefit.** It needs the AI model even to cut the text, and still
  scores lower.
- **Decision: keep `hc-v1-t192-o32`.** If the project later adds an AI step that reads the top
  passages and writes an answer, `para-v1` and `fixed-v1` are worth testing again, because longer
  passages give such a step more to read.

For uploaded documents (37 questions) the picture is the same: no significant differences.

**Related check, embedding models.** `kb.cli compare-embeddings` compares MiniLM with another free
local model, BGE-small, on the same chunks. MiniLM scored 0.917 and BGE-small 0.904. The difference
is not significant, so MiniLM stays.

---

## Command cheat sheet

Run from the project root in PowerShell.

| What | Command |
| --- | --- |
| Start the website and search service | `npm run dev:all` |
| Score the live search | `.venv\Scripts\python -m kb.cli evaluate` |
| Fail if accuracy dropped | `.venv\Scripts\python -m kb.cli evaluate --check` |
| Save today's scores as the baseline | `.venv\Scripts\python -m kb.cli evaluate --save-baseline` |
| Score uploaded-file questions | `.venv\Scripts\python -m kb.cli evaluate --uploads` |
| Compare chunking strategies (about 3 min) | `.venv\Scripts\python -m kb.cli compare-chunking` |
| Compare embedding models | `.venv\Scripts\python -m kb.cli compare-embeddings` |
| Run the Python tests | `.venv\Scripts\python -m pytest` |
| Run the website tests | `npm test` |

Reports are written to `results/` as `.md` (readable) and `.json` (full data).

## Where the code is

| Area | Files |
| --- | --- |
| Upload flow, checks, duplicates, publish, delete | `kb/uploads/manager.py` |
| Readers | `kb/uploads/pdf_file.py`, `docx_file.py`, `sheet_file.py` |
| OCR | `kb/uploads/ocr.py`, `kb/uploads/windows_ocr.ps1` |
| Shared building blocks and Markdown output | `kb/uploads/document.py`, `kb/uploads/extract.py` |
| Upload page | `src/modules/help-articles/components/UploadArticleForm.tsx` |
| Evaluation commands | `kb/evaluation/studies.py` |
| In-memory search, misspellings, significance | `kb/evaluation/offline.py` |
| Scores | `kb/evaluation/metrics.py` |
| Generated test documents | `kb/evaluation/upload_set.py`, `benchmarks/uploads_v1/` |
| Current chunker | `kb/content/chunker.py` |
| Alternative chunkers | `kb/content/strategies.py` |
| Tests | `tests/knowledge_base/test_upload_formats.py`, `test_uploads.py`, `test_evaluation_studies.py` |

## Known limits and sensible next steps

**Limits:**

- **AI-written test questions.** Until a person reviews them, the scores compare options but do not
  prove real-world accuracy.
- **Small test set.** 78 questions cannot show small differences, such as 0.92 against 0.94.
- **Exact codes and typos.** Smart search is weak at exact codes in tables (`EQ-057`) and at
  misspelt questions.
- **OCR.** It can misread names and numbers on poor scans, so check the preview. Handwriting was not
  tested.
- **Linux deployment.** A Linux server needs Tesseract for OCR.
- **Old Excel files.** `.xls` files must be saved as `.xlsx` first.

**Next steps, in order of value:**

1. Have a person review the test questions.
2. Add **hybrid search** (keyword and smart search combined) for codes and typos.
3. Collect real user questions and add them to the test set.
