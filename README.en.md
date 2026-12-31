# Radar de Editais (Tender Radar)

[Português](README.md)

Reads Brazilian public tenders published on [PNCP](https://pncp.gov.br), the national public procurement portal. It
extracts the data that decides whether to bid (value, deadline, process number, bidding mode, price registration, lots
reserved for small businesses) and recommends whether to take part. Every answer comes with the quote and the page it came
from. No proof in the text, no answer.

PNCP publishes the same facts twice: in structured fields and inside the PDF. This project uses the fields as ground truth
to measure how well the PDF was read, with no manual labeling.

The code, the commands and the output are in Portuguese. The terms you will meet most:

| Portuguese | Meaning |
|---|---|
| edital | The tender notice, the PDF this project reads |
| pregão eletrônico | Electronic reverse auction, the usual way Brazilian agencies buy |
| registro de preços | Price registration: a framework agreement, with no obligation to buy |
| ME/EPP | Micro and small businesses, which some tenders are reserved for |

## Results

208 PNCP records published from December 1 to 10, 2026, 204 of them with readable text, 43 thousand passages. Test set, with
no tuning done on it. Machine: 4 cores, no GPU.

### Finding the right passage inside a tender

686 questions about 134 tenders, with a median of 185 passages each. Hit@5: is the answer in one of the 5 passages?

| Method | @1 | @5 (95% CI) | @10 | Time |
|---|---|---|---|---|
| BM25 | 0.20 | 0.44 (0.40 to 0.47) | 0.58 | 8 ms |
| Dense (e5-small) | 0.23 | 0.49 (0.44 to 0.52) | 0.61 | 19 ms |
| Hybrid (BM25 + dense) | 0.25 | 0.51 (0.48 to 0.55) | 0.62 | 26 ms |
| BM25 + cover pages | 0.48 | 0.81 (0.77 to 0.84) | 0.89 | 10 ms |
| **BM25 + cover pages + answer format** | **0.70** | **0.93 (0.91 to 0.95)** | **0.95** | 14 ms |
| Hybrid + cover pages + answer format | 0.68 | 0.92 (0.90 to 0.94) | 0.96 | 35 ms |

The gain came from looking at the errors, not from a bigger model. "Proposal submission deadline" matches dozens of clauses;
the date sits in a short table on the first page. So the first two pages enter the fusion as one more list, and the passage
has to contain an amount in reais, a date or a code, depending on the question.

The reranker (bge-reranker-v2-m3) didn't pay off: on 60 test questions, hit@5 of 0.85 against 0.90 without it, and 2.3 s per
question instead of 12 ms.

### Extracting the data

Rule (regular expressions) on the 139 test tenders:

| Field | Precision | Recall |
|---|---|---|
| Total value | 0.87 | 0.71 |
| Deadline | 0.93 | 0.88 |
| Process number | 0.84 | 0.77 |
| Bidding mode | 0.91 | 0.85 |
| Price registration | 0.83 | 0.83 |

Two fixes came after the first measurement, and the test set was measured once for each:

- **Deadline (December 29, 2026):** the rule started ignoring dates up to April 2021, such as those of the laws a tender
  cites. Precision used to be 0.90: three wrong answers are no longer given.
- **Total value (December 31, 2026):** the rule now skips legal thresholds ("items of up to R$ 80,000.00") and instalments
  ("maximum monthly value"). Precision used to be 0.84: errors fell from 13 to 10 across 115 tenders, with no extra correct
  answers. These are few cases, and the difference may be chance. On the tuning tenders the gain looked larger, with 3 more
  correct answers.

Rule and local LLM (Qwen3.5 2B) on the same 49 cases (value, deadline and process number of 23 tenders; 95% CI):

| Reader | Precision | Recall |
|---|---|---|
| Rule | 0.95 (0.82 to 0.99) | 0.81 (0.67 to 0.90) |
| LLM with verifier | 0.93 (0.78 to 0.98) | 0.63 (0.48 to 0.76) |
| Both together | 0.93 (0.81 to 0.97) | 0.88 (0.76 to 0.95) |

- **The 2B model alone loses to the rule on recall.** It adds 4 correct answers the rule doesn't find, at 20 s per field. The
  difference between "both together" and "rule" is 3 cases: a hint, not proof.
- When both read the same value, 23 out of 24 are right. In the remaining case the one that is wrong is PNCP: the agency typed
  the auction number in the process number field.
- When the tender didn't have the data, the LLM abstained all 6 times. No value was made up.
- In one tender the readers disagreed on the deadline because the tender contradicts itself: December 15 on the cover, October
  15 on page 203.

Precision: correct answers over answers given. Recall: correct answers over the data the tender states.

### Finding tenders in the collection

135 questions; each one is the description of an item, and the answer is the tender that buys it. This is a floor, because
another tender with the same product counts as an error.

| Signals | @1 | @5 | @10 |
|---|---|---|---|
| Subject of the contract | 0.39 | 0.54 | 0.59 |
| Passages | 0.56 | 0.71 | 0.78 |
| Subject + passages (default) | 0.48 | 0.73 | 0.83 |

### Predicting the winning price (tested and dropped)

The Radar says whether a tender is worth bidding on, but not at what price. I tested predicting the winner's discount over the
estimated price, using only what PNCP publishes before the auction. The bar was set before collecting the data: an error at least
10% lower than the best simple guess.

| 1,967 items from 601 auctions, September 2026 | Mean error in the discount |
|---|---|
| Guess: median of the state | 20.9 points |
| Model (LightGBM, with the item's text) | 20.2 points |

The model's error is 3.6% lower (95% CI: 1.1% to 5.9%). **It failed, so it is not in the product.** The range that should contain
the real price 80% of the time contained it 67% of the time.

- **More data doesn't help.** On the tuning auctions, the gain was 3.8% with a quarter of the training set and 4.7% with all of it.
- **The discount belongs to the auction more than to the item.** Knowing the discount of the other items in the same auction
  would cut the error by 33%. It is probably that day's competition, which nobody knows before bidding.
- For reference, the winner was 20% below the estimate, at the median. The middle half went from 2% to 43%.

## How it works

```
PNCP ──> PDFs ──> pages ──> passages ──> Postgres (BM25 + pgvector)
                                             │
        ┌─────────────── search: BM25 + dense + cover pages, fused with RRF
        ▼
   extractor (LLM, one field at a time) ──> verifier (code) ──> second reader (rule) ──> decision
        ▲                                       │
        └──── rejected: goes back with the reason and more passages
```

| Stage | File | The decision worth explaining |
|---|---|---|
| Collection | `pncp.py` | Samples result pages with a fixed seed. Opens ZIPs. Resumes where it stopped. |
| Pages | `paginas.py` | A passage never crosses pages, so the quote points to the exact page. Replaced versions of a tender are discarded: the agency republishes and leaves the old file in the same record, with the old deadline. |
| Index | `banco.py`, `schema.sql` | BM25 in SQL, because `ts_rank` ignores how rare a term is. |
| Search | `busca.py` | Inside one tender the vector search is exact; HNSW only serves the whole collection. |
| Agents | `agentes.py` | The verifier is code: the quote has to exist in the passage, contain the value and carry its label. |
| Rules | `regras.py` | Regular expressions are the second reader. Only data read the same way by both can veto a tender; the rest becomes a pending item, with the page to check. |
| LLM | `llm.py` | Same interface for a local open model and for Claude. |

## Run it

You need [uv](https://docs.astral.sh/uv/) and Docker. The default LLM is local (Qwen3.5 2B, 1.3 GB) and needs no key.

```bash
docker compose up -d --wait
uv run radar-editais coletar --alvo 200
uv run radar-editais indexar
uv run radar-editais buscar "central de atendimento telefônico"
uv run radar-editais analisar <id-do-edital> --ramo "operação de call center" --porte demais
uv run uvicorn radar_editais.api:app
```

In order: collect 200 tenders, index them, search the collection ("telephone call center"), analyze one tender by its id, and
start the API. `--ramo` is what the company does and `--porte` is its size: `ME` (micro), `EPP` (small) or `demais` (any other).

To use Claude, pass `--llm claude`:

```bash
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

The prebuilt llama.cpp package only uses AVX2. On a CPU with AVX512 or AMX, building for the machine makes reading faster:

```bash
CMAKE_ARGS="-DGGML_NATIVE=ON" uv pip install --reinstall-package llama-cpp-python --no-deps --no-sources \
  --index-url https://pypi.org/simple --no-binary llama-cpp-python "llama-cpp-python==0.3.38"
uv run --no-sync radar-editais analisar <id-do-edital>
```

## Evaluate

```bash
uv run python evals/gabarito.py
uv run python evals/busca.py --parte teste --metodos bm25 hibrida bm25+capa:tipo
uv run python evals/extracao.py --modelo regra --parte teste
uv run python evals/extracao.py --modelo local --parte teste --editais 24 --campos valor_total prazo_propostas processo
uv run python evals/acervo.py --parte teste
uv run python evals/preco/coletar.py teste 20260901 20260930 600   # the other periods are at the top of the file
uv run python evals/preco/embutir.py treino ajuste teste
uv run --with lightgbm --with scikit-learn python evals/preco/medir.py teste
RADAR_BANCO_TESTE=postgresql://... uv run pytest
```

- 30% of the tenders form the `dev` set, the only one used for tuning. The numbers in this file are from the `teste` (test)
  set, measured once; the exception is the deadline read by the rule, measured again after a fix.
- PNCP's total adds up rounded items and differs slightly from the tender, so the value accepts a 0.5% difference.
- When PNCP and the PDF disagree (a deadline postponed without replacing the file, for example), the case is left out.

### Guarding against regressions

Every pull request runs the unit tests, with an empty Postgres, and goes through
[Portão de Qualidade](https://github.com/NebulozLTDA/portao-qualidade), a quality gate that compares the rule-based extraction
with the one on `main` over 288 cases from the 65 tuning tenders and fails if it got worse. To run the gate before pushing:

```bash
uvx --from git+https://github.com/NebulozLTDA/portao-qualidade portao rodar --base origin/main
```

- It sees drops of 2.4 points or more; smaller ones usually get through. A defect that affects one or two tenders needs a unit
  test: reading the date of a law as the deadline, already fixed, changes 1 of the 288 cases and wouldn't be blocked.
- It only watches the rule. Search, LLM, PDF reading and splitting into passages still need the commands above, run by hand.
- `evals/portao/editais.jsonl` has excerpts of tenders published on PNCP: the start of each one and the text around dates,
  amounts, process numbers and bidding mode. Personal ID numbers (CPF and RG), staff registration numbers, emails and phone
  numbers were masked. Names of public servants stay as in the official document.
- The shortened text gives the same result as the full one in 30 of 33 simulated changes. The three that differ read the
  tenders in a different quantity or order. For that kind of change, use `evals/extracao.py`.

## Known limits

- `exclusivo_me_epp` (reserved for small businesses) has no measured precision, because PNCP marks "Sem benefício" (no
  benefit) on items that the tender reserves for ME/EPP. That is why the field only creates a pending item, never a veto.
- The final recommendation was not evaluated: there is no ground truth for "the company should bid". Only extraction and search
  have it.
- The price measurement only has auctions with a published result, decided by lowest price and with a public estimate. A new
  collection brings other auctions, because PNCP changes.
- The comparison with the LLM uses 49 cases. Claiming small differences would take more tenders.
- There is no OCR: 2 of the 208 records are images only and are left out. Another 2 have a PDF the library can't open.
- A full analysis takes close to 2 minutes on 4 cores with no GPU.
- The Claude path (`--llm claude`) has a unit test, but has never run against the real API.
- The tenders come from ten days of one month. Other periods may have a different mix of agencies and document templates.

## License

The code is under the [MIT](LICENSE) license. It does not cover the tender texts in `evals/portao/editais.jsonl`, which are
public documents from PNCP. The models are downloaded separately and have their own licenses.
