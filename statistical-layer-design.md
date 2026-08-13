# Statistical and NLP validation layer

**Status:** design only. Nothing here is implemented.
**Prerequisite:** `tests/parity/` green at Tiers 1, 2 and 4.
**Motivation:** Python was chosen over TypeScript for one reason — deterministic linguistic validation is a solved problem in Python and an unsolved one in Node. This document is the cash-in.

---

## 1. The premise

Every rule in the parity port is a *count* or a *correspondence*: this many sections, these outcome ids, that diagram keyword. Those rules are correct, cheap, and will not be replaced.

What they cannot do is measure language. Four rules already try, and all four are regexes doing a linguist's job:

```python
# validate.py:330-332
def sentences(prose: str) -> list[str]:
    parts = re.split(r"(?<=[.?!])\s+", prose)
    return [s.strip() for s in parts if len(s.split()) > 1]
```

```python
# validate.py:797-803
def mentions(forms: list[str], text: str) -> bool:
    """Anchored at the start of a word only, so an inflection still counts as a mention.

    `layer` is met by "layers" and by "layered". It is not met by "multilayer", which is a
    different word rather than the same one used again.
    """
    return any(re.search(r"\b" + re.escape(f), text) for f in forms)
```

Plus `prose_of()` (`validate.py:323-327`), a five-line Markdown stripper, and `BANNED_PROSE`, a three-word blocklist.

And one house-style rule is **not enforced at all**. `house-style.yaml`'s `register.rhythm` says:

> *"Vary sentence length deliberately. A short sentence after two long ones lands. A page of uniformly medium sentences reads as a manual regardless of the words in it."*

Nothing counts that. A lesson of forty consecutive 19-word sentences passes both current sentence checks with room to spare — the average is 19 and the longest is 19 — and is the exact failure mode `rhythm` describes.

---

## 2. Concrete failures of the current implementation

### 2.1 `sentences()` — abbreviation splitting

`re.split(r"(?<=[.?!])\s+", prose)` splits on any period followed by whitespace. In a networking course, all of the following break:

| Text | Current split | Effect on the measurement |
|---|---|---|
| `The resolver caches it, e.g. for the TTL.` | 2 sentences | average pulled **down**; a long sentence hidden by being cut in half |
| `A U.S. registrar signs it.` | 3 sentences | two 1-word fragments are dropped by the `> 1` filter, so the *count* also drops |
| `The header is 20 bytes. i.e. five words.` | 3 sentences | same |
| `See RFC 8446. It replaced 1.2.` | 2 (correct, by luck) | — |

Every one of these makes the average **lower** and the longest sentence **shorter** than reality. The check is therefore **biased toward passing** — the wrong direction for a quality gate. The four fixture values `[31, 33, 37, 42]` are lower bounds, not measurements.

The `len(s.split()) > 1` filter is a second, hidden bias: it silently discards one-word sentences, which `house-style.yaml` explicitly permits (*"Fragments are allowed where they carry emphasis. Like this one."*). So the current average is computed over a set that excludes exactly the device the style guide encourages.

### 2.2 `mentions()` — prefix-only pseudo-stemming

`re.search(r"\b" + re.escape(form), text)` has a left word boundary and **no right boundary at all**. Its behaviour on the fixture's own glossary:

| Term | Matches | Should match | Verdict |
|---|---|---|---|
| `layer` | `layers`, `layered`, `layering` | yes | correct, by luck |
| `record` | `recording`, `recorded` | yes | correct |
| `record` | `recordkeeping` | no | **false positive** |
| `port` | `portable`, `portion`, `portfolio` | no | **false positive** |
| `index` | — | `indices` | **false negative** |
| `resolver` | — | `resolution` | acceptable miss (different lemma) |
| `SNI` | `SNIfter` | no | **false positive** |

The fixture's glossary contains both `port` and `record` — both prefix-collision-prone. So the retrieval and spacing checks — the two rules `validate_spacing`'s own docstring frames as the ones nothing else in the pipeline can see — are the **least reliable in the validator**. A false positive is the failure that matters: the course claims a term is retrieved when it never is, and does so silently.

Note also a live behavioural divergence between the two predecessors: v1's `mentions()` is case-**sensitive** but lowercases both text and forms beforehand (`validate.py:794`, `:831`); v2's `spacing.ts:22` passes the `i` flag and does **not** lowercase. They agree on the fixture. They will not agree forever.

### 2.3 The LLM scorers overlap with statistics

v2's `distractors.ts:20-27` lists three failure modes for a multiple-choice item. The third:

> *"the option can be eliminated without knowing the material at all… An option that is twice as long as the others, or the only one that does not grammatically follow the stem, is free to eliminate — the item still looks fine and still measures nothing."*

**"Twice as long as the others" is arithmetic.** It is currently being paid for as an LLM judgement.

Similarly, `outcome-coverage.ts` asks whether an outcome is *taught* versus merely *named*. The "named" half is lexical overlap — a TF-IDF cosine. Only the "taught" half needs a model. Moving the cheap half into statistics makes the expensive half *sharper*, because the model stops spending attention on the part a `len()` could have answered.

---

## 3. Proposed checks

**FAIL** blocks the run. **WARN** is reported and does not block. **SCORE** goes to Langfuse and never blocks.

### C-1 — Punkt sentence segmentation

- **Measures:** sentence boundaries, correctly.
- **Library:** `nltk` — `PunktSentenceTokenizer`, with `punkt_tab` **vendored into the repo**, not fetched at runtime (§6).
- **Rule:** replace `sentences()`. Train nothing; seed the abbreviation set from `constants.py`:
  ```python
  PUNKT_ABBREVIATIONS: Final = frozenset({
      "e.g", "i.e", "etc", "cf", "vs", "approx", "fig", "no",
      "dr", "mr", "ms", "u.s", "rfc", "sec", "ch", "al",   # "et al."
  })
  ```
- **Severity:** the existing FAILs (`average < 20`, `longest <= 30`) keep their severity. Only the *input* changes.
- **Catches:** every row in §2.1. Expected effect on the fixture: `[31, 33, 37, 42]` move **upward** or stay put, never down, and a fifth lesson may join them.
- **Cost:** ~50 MB of `nltk_data`, ~200 ms one-off load. Cache the tokenizer at module scope.

### C-2 — Lemma and phrase term matching

- **Measures:** whether a glossary term is genuinely used again, in any inflected form, without prefix collisions.
- **Library:** **spaCy**, not NLTK's WordNet lemmatiser. The deciding factor is multi-word terms — four of the fixture's seventeen are phrases (`certificate authority`, `header field`, `start line`, `TCP connection`) and spaCy's `PhraseMatcher` handles those natively where WordNet does not.
- **Rule:**
  ```python
  from spacy.matcher import PhraseMatcher
  matcher = PhraseMatcher(nlp.vocab, attr="LEMMA")
  matcher.add(term, [nlp(form) for form in term_forms(entry)])
  mentioned = bool(matcher(nlp(text)))
  ```
  Lemma-attribute matching means `resolver` matches `resolvers` but **not** `resolution` (different lemma) and **not** `portable` (different token). That is correct on both sides of the current error.
- **Severity:** `ret` and `spc` keep FAIL/transient exactly as in parity.
- **Catches:** `port`→`portable` (false positive, silently marking a term retrieved when it is not); `index`→`indices` (false negative, a spurious defect no agent can fix). Both currently possible on the fixture's own glossary.
- **Risk:** the check most likely to change the defect set, because retrieval and spacing run over the whole course. Gate behind `STAY_LEMMA_MATCHING=1` for a full release before it becomes the default.

### C-3 — Readability banded to `learner_profile.experience`

- **Measures:** whether the prose is pitched at the declared audience.
- **Library:** `textstat` (Flesch–Kincaid grade, Gunning fog, Dale–Chall). Pure Python, no model download, ~1 ms per lesson.
- **Data:** `audience.yaml` already carries `learner_profile.experience`, constrained to `beginner | intermediate | advanced`. The band table lives in `constants.py`, so the lesson-writer prompt is told the same number the validator enforces:
  ```python
  READABILITY_BANDS: Final[dict[str, tuple[float, float]]] = {
      # (min, max) Flesch-Kincaid grade. Technical prose about networking cannot
      # reach grade 8 without lying, so the beginner floor is not 6.
      "beginner":     (8.0, 13.0),
      "intermediate": (9.0, 15.0),
      "advanced":     (10.0, 17.0),
  }
  ```
- **Severity:** **WARN** on the upper bound (too hard for the declared audience — actionable). **SCORE** on the lower bound (suspiciously easy prose is usually vague prose, but that is a judgement, not a defect). **Never FAIL** — see §4.
- **Catches:** a `beginner` course whose theory sections are written at grade 16. Nothing detects that today; a 20-word average is satisfiable by long chains of short jargon-dense clauses.

### C-4 — Sentence-length variance

- **Measures:** the `rhythm` rule, currently unenforced.
- **Library:** `statistics` (stdlib). No dependency.
- **Rule:** over ≥10 sentences of a lesson's prose,
  ```python
  cv = statistics.pstdev(lengths) / statistics.fmean(lengths)   # coefficient of variation
  ```
  with `MIN_SENTENCE_LENGTH_CV = 0.35` in `constants.py`. **Calibrate against the four fixture lessons before shipping** — they were written by an agent reading `house-style.yaml`, so they are the closest thing to a positive control that exists.
- **Severity:** **WARN**, plus **SCORE** `prose.sentence_cv` per lesson. The most subjective check proposed and the one most likely to need tuning; a score makes the tuning observable instead of a debate.
- **Catches:** forty consecutive 19-word sentences — a page passing both current checks and reading, in `house-style.yaml`'s own words, "as a manual regardless of the words in it".
- **Companion score:** the fraction of sentences under 8 words. `rhythm` endorses fragments; if the variance check pushes agents toward long/short alternation, it should be visible that they are producing real short sentences rather than padding.

### C-5 — Undefined-jargon detection via corpus frequency

- **Measures:** technical terms a lesson uses without ever defining, and which are not in the glossary.
- **Library:** `wordfreq` (`zipf_frequency`) as the frequency oracle; `spacy` for noun-chunk extraction. `nltk.corpus.brown` is the zero-extra-dependency fallback but has a 1961 vocabulary — it flags `bytes` and misses `telegram`. `wordfreq` is worth the dependency.
- **Rule:** for every noun and noun-chunk in a lesson's prose,
  ```python
  is_jargon  = zipf_frequency(token.lemma_, "en") < JARGON_ZIPF_FLOOR   # 3.0
  is_covered = (term in glossary_terms
                or term in plan.lesson.terminology_introduced
                or term in profile["prerequisites"]["assumed"])
  ```
  Report `is_jargon and not is_covered`. Zipf 3.0 ≈ one occurrence per million words: `resolver`, `handshake`, `idempotent` sit below it; `request`, `server`, `address` sit well above.
- **Severity:** **WARN** initially, with a per-course allowlist in `course.yaml`; promote to **FAIL** once the false-positive rate is under one per lesson. Report at most the five lowest-frequency offenders per lesson — forty warnings is not a defect list, it is noise.
- **Catches:** the most common real failure of generated technical prose — a term introduced in passing, never glossed, then relied on two lessons later. **This is a genuinely new class of defect, not a better version of an existing one:** `terminology_introduced` is checked for *consistency with the glossary* (`validate.py:1205-1212`) and never for *completeness against the prose*.
- **Interaction with cognitive load:** `LOAD_BANDS` caps *declared* new terms per module at 6/10/15. This measures *undeclared* ones. Together they close the loop, and **SCORE** `prose.undeclared_jargon` per module is directly comparable to the band.

### C-6 — TF-IDF near-duplicate quiz items within an outcome

- **Measures:** two quiz items or two exercises testing the same thing twice.
- **Library:** `scikit-learn` — `TfidfVectorizer(ngram_range=(1,2), sublinear_tf=True)` + `cosine_similarity`.
- **Rule:** within each outcome's item set (items sharing an `assesses` id), flag any pair with cosine ≥ `QUIZ_DUPLICATE_COSINE = 0.75` over `prompt` concatenated with the correct option's text. **Per outcome, not per quiz** — items assessing different outcomes are *supposed* to look different, and comparing across outcomes just measures topic overlap.
- **Severity:** **WARN** at 0.75, **FAIL** at 0.90 (a near-verbatim repeat is not a judgement call). Plus **SCORE** `quiz.max_intra_outcome_similarity`.
- **Catches:** the characteristic failure of a quiz generator asked for N items per outcome — one good item and N−1 paraphrases. Current rules count items and check Bloom levels; they cannot see that three items are the same item. Combined with the existing "outcome has a quiz item" check, this turns *coverage* into *distinct coverage*.
- **Cheap companion — the "twice as long" giveaway from `distractors.ts`:** for each multiple-choice item, if `len(correct.split()) > 1.8 * mean(len(o.split()) for o in incorrect)`, WARN. Four lines, no dependency, and it removes one of the three things the LLM scorer is currently paid to look for.

### C-7 — Outcome ↔ prose lexical coverage

- **Measures:** whether the lesson prose actually addresses the outcome, or merely lists it.
- **Library:** `scikit-learn` TF-IDF over the lesson's *sections*, plus spaCy lemmas for the outcome statement's content words.
- **Rule:** for each outcome, take its content lemmas (drop the leading Bloom verb and stopwords), then measure what fraction appear in the sections whose `covers_outcomes` names it:
  ```python
  coverage = len(outcome_lemmas & section_lemmas) / len(outcome_lemmas)
  ```
  with `OUTCOME_LEXICAL_COVERAGE_MIN = 0.5`.
- **Severity:** **WARN**, plus **SCORE** `outcome.lexical_coverage` per outcome.
- **Catches:** the *"mentioned"* half of v2's `outcome-coverage` verdict enum — an outcome named in a heading and never developed.
- **It does not replace the LLM scorer, it pre-filters it.** A section can use every word of the outcome and teach nothing, so the *"taught"* half still needs a model. Run the model only on outcomes scoring above the lexical floor, and its remaining question is the one only a model can answer. That is the correct division of labour, and it cuts scorer spend roughly in proportion to how bad the prose is.
- **Honest limitation:** lexical overlap is fooled by synonymy, which is precisely what a good writer produces. Never FAIL on it.

---

## 4. Summary and severity discipline

| # | Check | Library | Threshold | Severity | New class? |
|---|---|---|---|---|---|
| C-1 | Punkt segmentation | nltk | replaces `sentences()` | FAIL (inherited) | fixes existing |
| C-2 | Lemma/phrase matching | spaCy | replaces `mentions()` | FAIL (inherited) | fixes existing |
| C-3 | Readability band | textstat | FK 8–13 (beginner) | WARN + SCORE | **yes** |
| C-4 | Sentence-length CV | `statistics` | CV ≥ 0.35 | WARN + SCORE | **yes** (`rhythm`) |
| C-5 | Undefined jargon | wordfreq + spaCy | Zipf < 3.0, unglossed | WARN → FAIL | **yes** |
| C-6 | Duplicate quiz items | scikit-learn | cos ≥ 0.75 / 0.90 | WARN / FAIL | **yes** |
| C-7 | Outcome lexical coverage | scikit-learn + spaCy | ≥ 0.5 | WARN + SCORE | pre-filter |

Three of the seven are FAILs that already exist and become more accurate. Three are genuinely new WARNs. One is a cost reduction on an existing LLM scorer.

**The severity discipline is not incidental.** C-3, C-4 and C-7 never FAIL, because a hard failure on a proxy metric teaches the generator to game the proxy. Hard-fail on Flesch–Kincaid and agents will write choppy prose to hit the number, which is worse than the disease. A statistical measure earns the right to block only after it has been observed not to be gameable — which is what §5's promotion criteria are for.

---

## 5. A/B methodology — running both layers and diffing

The layer ships **beside** parity, never in place of it, until the diff is understood defect by defect.

```python
# stay/validate/__init__.py
def validate_course(root, *, strict=False,
                    layer: Literal["parity", "statistical", "both"] = "parity"):
    report = _parity_pass(root, strict=strict)
    if layer == "parity":
        return report
    stats = _statistical_pass(root, strict=strict)
    if layer == "statistical":
        return stats
    report.divergence = diff_reports(report, stats)   # both: parity decides, stats observes
    return report
```

`layer="both"` becomes the default for a full release: **the parity pass alone determines the exit code**, and the statistical pass runs purely to produce a diff. Nothing about the pipeline's behaviour changes; only the observability does.

```bash
course validate courses/how-http-requests-travel --layer=both --json > /tmp/both.json
course validate courses/how-http-requests-travel --layer=parity --json > /tmp/parity.json
```

The one guarded invariant:

```python
# tests/statistical/test_ab.py
@pytest.mark.parametrize("slug", ALL_FIXTURE_COURSES)
def test_statistical_layer_is_a_superset_of_parity(slug):
    """The invariant that makes the layer safe to ship.

    Every defect parity finds, the statistical layer must also find. The reverse
    is not required — new checks are the point. A defect parity finds and
    statistics does not is a REGRESSION, and it is the only thing this test
    guards, because it is the only way the new layer can make the pipeline worse.
    """
    parity = validate_course(slug, layer="parity")
    stats = validate_course(slug, layer="statistical")
    lost = {d.parity_key for d in parity.failures()} - {d.parity_key for d in stats.failures()}
    assert not lost, f"statistical layer LOST these parity defects: {sorted(lost)}"
```

Two exemptions, each named in a `KNOWN_DIVERGENCES` table with a reason and a date, each reviewed by a person before it is added:

1. **C-1 changes segmentation**, so a `longest sentence 31 words <= 30` defect could in principle disappear if that 31-word "sentence" was actually two. The **expected direction is the opposite** (numbers go up), so any disappearance is a finding worth reading, not a rubber stamp.
2. **C-2 changes matching**, so a `ret`/`spc` defect can disappear when it was a false positive. Each disappearance must be justified against the specific glossary term.

Note that the glossary code-point sort is *not* on this list: it was fixed in the parity port itself (`GLOSSARY_SORT_CASEFOLD = True`), so both layers already agree about it.

Push the diff to Langfuse on every run, so divergence is a time series rather than a one-off investigation:

```python
score("layer.parity_defects", len(parity.failures()), data_type="NUMERIC")
score("layer.statistical_defects", len(stats.failures()), data_type="NUMERIC")
score("layer.lost_from_parity", len(lost), data_type="NUMERIC",
      comment="; ".join(sorted(lost)) or "none")
score("layer.new_findings", len(gained), data_type="NUMERIC")
```

`layer.lost_from_parity` should be flat at zero forever. The day it is not, the trace naming the run that did it is one click away.

**Promotion criteria** — the layer becomes the default when, over at least five distinct courses:

- `layer.lost_from_parity == 0` on every run;
- every new FAIL-severity check has produced zero false positives that a human reviewer disputed;
- C-3 through C-7 have been WARN-only for a full release cycle with their thresholds unchanged.

---

## 6. Risk: NLTK changes behaviour, and behaviour change is what the parity guarantee forbids

This is why the layer is a separate document and a separate release rather than a branch of the parity work. Five distinct hazards:

1. **The parity harness must stay on regex forever.** `tests/parity/reference/validate_v1.py` is vendored and frozen, so it can never acquire an NLTK dependency. The port's parity pass must be equally frozen: **C-1 and C-2 are new functions in `validate/text_nlp.py`, never edits to `validate/text.py`.** `text.py` becomes append-only once Tier 1 is green, enforced with a CODEOWNERS entry and a CI check that its hash has not moved without an accompanying parity-test update.

2. **Punkt model versions are not stable across NLTK releases.** `punkt` → `punkt_tab` in NLTK 3.8.2 changed the data format *and* the download name; a future release can retrain the model, and the same prose then segments differently, silently moving `longest sentence` values. Mitigations: pin `nltk==3.9.x` **exactly** (not `>=`), **vendor `nltk_data/tokenizers/punkt_tab/english/` into the repo**, and add a golden test:
   ```python
   # tests/statistical/test_segmentation_golden.py
   GOLDEN = {  # lesson id -> (sentence count, longest word count)
       "m01-l01": (..., 33), "m01-l02": (..., 37),
       "m01-l03": (..., 31), "m02-l01": (..., 42),
   }
   ```
   Fill in the real numbers on the day C-1 lands. Any NLTK upgrade that moves them becomes a deliberate decision with a diff attached.

3. **spaCy model versions are worse.** `en_core_web_sm` is versioned independently of spaCy and its lemmatiser output *does* change between minor versions. Pin the exact wheel URL, never `spacy download`:
   ```toml
   dependencies = [
     "spacy==3.8.*",
     "en_core_web_sm @ https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl",
   ]
   ```

4. **Runtime downloads make the validator non-hermetic.** `nltk.download()` inside a validator is a network call in a hook, in CI, and on a plane. Ban it: `NLTK_DATA` points at the vendored directory, and a startup assertion fails loudly if the data is absent rather than silently falling back to a download.

5. **`wordfreq` and `textstat` carry their own corpora.** Same treatment — exact pins, plus a canary asserting `zipf_frequency("resolver", "en")` is within tolerance of its expected value. One line, and it catches a corpus change before it silently reclassifies half a lesson's vocabulary as jargon.

**The structural mitigation behind all five:** the statistical layer never determines an exit code until the promotion criteria in §5 are met. Until then, an NLTK upgrade that changes behaviour changes a Langfuse chart, not whether a course ships. That is the whole point of shipping the layer as scores first and defects second.

---

## Source references

| File | What it supplies |
|---|---|
| [`../stay-learning/.github/skills/course-state/scripts/validate.py`](../stay-learning/.github/skills/course-state/scripts/validate.py) | `sentences()` (`:330`), `mentions()` (`:797`), `prose_of()` (`:323`), `validate_spacing()` (`:806`), the constants block (`:32-126`) |
| [`../stay-learning/.github/skills/instructional-design/assets/house-style.yaml`](../stay-learning/.github/skills/instructional-design/assets/house-style.yaml) | `register.rhythm` (the unenforced rule), `limits`, `banned_words` |
| [`../stay-learning-mastra/src/mastra/validators/spacing.ts`](../stay-learning-mastra/src/mastra/validators/spacing.ts) | v2's `mentions()` — the case-sensitivity divergence in §2.2 |
| [`../stay-learning-mastra/src/mastra/validators/prose.ts`](../stay-learning-mastra/src/mastra/validators/prose.ts) | v2's sentence splitting and word counting |
| [`../stay-learning-mastra/src/mastra/scorers/distractors.ts`](../stay-learning-mastra/src/mastra/scorers/distractors.ts) | the three distractor failure modes; the third is arithmetic (§2.3, C-6) |
| [`../stay-learning-mastra/src/mastra/scorers/outcome-coverage.ts`](../stay-learning-mastra/src/mastra/scorers/outcome-coverage.ts) | the taught/named distinction C-7 splits, and its own admission of being uncalibrated |
| [`../stay-learning/courses/how-http-requests-travel/`](../stay-learning/courses/how-http-requests-travel/) | the fixture; its 17-term glossary contains `port` and `record`, the two prefix-collision cases |
