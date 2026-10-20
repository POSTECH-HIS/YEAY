# Cue representation — design rationale and evidence

Last reviewed: 2026-10-20 (`feat/encoding-density`: §10 added; E1/E1b re-read in full). Scope: the Representation Design Lab (Explorer sections ⑦–⑧,
`backend/app/explore/{semantics,planner,encoding,design}.py`, `frontend/src/explore/design.ts`,
`frontend/src/components/explore/DesignLab.tsx`). Code is the source of truth; measurements are in
`docs/EVALUATION.md` §10.

This document records **why** each representation family exists, what the literature actually establishes, what is
only our hypothesis, and how each choice could be evaluated. It is deliberately conservative: none of the cited studies
evaluated AI-generated *social suggestions* during face-to-face *conversation* with the formats used here.

## 1. Research question and stance

How can an AI-generated social suggestion be translated into a short, glanceable cue without unnecessarily
interrupting the conversation or taking away the user's agency? The Lab treats this as a *design-space* question:

- **Diversity of meaning, not of style.** Families differ in *which semantic components* they carry (concept, action,
  relation, words), not in colours or icon sets.
- **One locked meaning.** Every representation is derived from one validated semantic decomposition of one suggestion,
  so differences between formats are representational, not different suggestions.
- **Unsupported is an answer.** A family that cannot carry the essential meaning is marked unsupported with its reason
  instead of being forced into the gallery.
- **No unsupported numbers.** The Lab reports counts (words, elements, relations, dictated words, measured on-screen
  area) and heuristic preservation verdicts. It reports no glance times, cognitive-load scores or rankings.

## 2. Pipeline (architecture)

Before (`feat/generation-inspector`): suggestion → one model call per gallery (explore-v5: 7 formats; strategy-v2:
6 strategies) → per-format keyword heuristics. The meaning reference was the suggestion text, each call re-read the
conversation, and the reason a format was used was implicit.

After (this branch), every stage has a structured, traced output:

```text
conversation turns 1..t (no future turns)
  └─ grounded social suggestion          explore-v5 (unchanged): action, category, key terms, evidence ids (validated)
       └─ LOCK → semantic decomposition  decompose-v2: claims (observed/inferred/hypothetical + utterance ids),
          │                              action, referent, target, typed relation, essential vs optional, constraints,
          │                              uncertainty, does-not-prescribe → validate_decomposition() (events, no rewriting)
          ├─ representation plan         plan-rules-v1: deterministic, configurable design-hypothesis rules → per family
          │                              candidate / caution / unsupported + rules fired + expected loss + requirements
          ├─ encoding                    encode-v2 writes only short words (anchor, question topic, endpoint labels,
          │                              steps, scaffold, full response) from the decomposition + cited utterances;
          │                              build_specs() builds data-only specs from fixed vocabularies
          ├─ semantic validation         preservation(): per component preserved/partial/omitted/contradicted/
          │                              cannot_determine + basis; researcher corrections (UI); verify-v1 (optional,
          │                              labelled model judgement)
          └─ researcher inspection       inspector A–E per card; participant preview (cue only, device frames, delivery)
```

The production Cue Engine (prompts, thresholds, gates, policies, statistics) is untouched; the Lab runs only on
researcher request through the Explorer's single-slot client.

## 3. Evidence table

Kinds: **F** = direct empirical finding reported by the authors; **I** = authors' stated implication or proposal;
**H** = our design hypothesis (untested); **D** = our implementation decision. "Read" = what we actually read
(literature verification on 2026-10-19).

| Id | Source (read) | Kind | Statement | What it does **not** establish |
|---|---|---|---|---|
| E1 | Janaka, Zhao & Sapkota, CHI 2023 (full text) | F | With calendar notifications on an OHMD during a vigilance task, the icon advantage of Study 1 disappeared once filler words were removed from the text (Study 2: no significant effects); it reappeared with *user-selected* icons, mainly where one icon stood for two words (Study 3). | Anything about conversation (explicitly untested), open vocabularies, or AI-generated content. |
| E1b | same | I | Pictograms help only if intuitive and unambiguous, highly familiar, and of encoding density > 1; icon notifications are "less suitable for general-purpose notifications"; icons are best used alongside text at first. | That our allowlisted icons meet these conditions (they have not been tested with anyone). |
| E1c | same (full text re-read 2026-10-20) | F/I | "Encoding density" is defined there as **the number of words an icon represents** (§7.2: one word = 1, "doctor's appointment" = 2). Study 3 varied it (1 vs 2); the icon advantage was "mostly attributed to the higher density conditions". The studied condition was *icon-augmented* notifications (icons mixed with text), chosen because "icons alone could be difficult to interpret"; icon-only was not a condition. Limitations: calendar notifications "with one secondary info"; conversing was not tested; extending to other notification types "should be done with care". | Our three-level *semantic* density (§10) — that is a different construct; that icon-only works at all; anything about conversation. |
| E2 | same | F/I | Making text concise (removing filler words) reduced interruption on its own (Study 1 vs 3 comparison by the authors). | That 1–3-word cues are comprehensible in conversation. |
| E3 | Janaka, ISMAR-Adjunct 2023 (full author draft) | I | A *proposed*, untested three-step process: deliver only necessary information, time delivery to receptivity, then reduce attention cost through presentation (vision region, graphical form, gradual luminance). Summarises earlier studies (paracentral/near-peripheral cues during conversation; fading reduces interruption). | New data; fade durations (NotiFade not read); that fading suits conversational cues. |
| E4 | Yang et al., SocialMind, IMWUT 2025 (full arXiv) | F/I | AR-glasses suggestions as 2–3 bullets plus an example sentence (≤ 70 words), refreshed at most every 3 s; N = 20 questionnaire without a baseline; "38.3% higher engagement" is an LLM-judge score on simulated dialogues. | Glanceability (70 words are read, not glanced); attention or agency effects. |
| E5 | Chen et al., LlamaPIE, Findings of ACL 2025 (full arXiv) | F/I | 1–3-word proactive prompts via bone-conduction audio; separate *when* and *what* models; responded in 5.8% of turns on real interviews; N = 15 user study, descriptive only (disruption 2.4 vs 4.73 for a reactive assistant). | Visual cues; open topic exploration (tasks were recall-heavy); significance. |
| E6 | Tanveer, Lin & Hoque, Rhema, IUI 2015 (full text) | F | During public speaking, sparse single words (3 s every 20 s) were preferred to continuous bars (22/30); audience raters found no significant differences. Not LLM-based, not conversation. | Conversation; content cues. |
| E7 | Ofek, Iqbal & Strauss, CHI 2013 (abstract only) | F (abstract) | Visual information in small batches, delivered while the participant was not speaking, was absorbed best and noticed least during conversation. | Numbers and N (not read). |
| E8 | McCrickard et al., TOCHI 2003 (abstract + definitions as restated by Janaka et al.) | I | Interruption–Reaction–Comprehension (IRC) as the evaluation frame for notification systems. | — (a framework, used here to name trade-offs) |

**Our hypotheses** (each is a rule in `planner.RULES` that can be switched off; all are untested):

| Id | Hypothesis | Related evidence (what it actually says) | Rule |
|---|---|---|---|
| H1 | If the essential meaning is a relation between concepts or experiences, a spatial/relational encoding can show it; without a grounded relation, a graph is decoration. | None direct. Motivated by the earlier generic node-link diagrams (EVALUATION §6). | R1 |
| H2 | An abstract social action (empathise, ask more) can be carried by a fixed action label or a familiar symbol. | E1b: only if familiar and unambiguous — **not shown for our icons**. | R2 |
| H3 | Concrete, imageable referents (food, running) can be drawn; abstract ones cannot without changing the meaning. | E1b (pictogram conditions); no study on scenes. | R3 |
| H4 | Suggestions with several qualifications (constraints, uncertainty) are not carried by icons alone. | E1b (icons alongside text; density). | R4 |
| H5 | When order is essential, a sequence layout is appropriate. | None. | R5 |
| H6 | When the suggestion depends on uncertainty, the cue should keep it visible. | None. | R6 |
| H7 | If no visual family carries the essential meaning, text (or nothing) is preferable to a misleading visual. | E2 (concise text reduces interruption). | R7 |
| H8 | A question-direction cue should exist only for suggestions that are questions. | None. | R8 |
| H9 | Scaffolds and complete responses decide part or all of the user's words; their effect on agency is unknown and may be negative or positive. | E4 delivers example sentences but does not measure agency. | R9 |
| H10 | Small displays need smaller word/element budgets (phone overlay 12/8, near-eye 6/5, minimal 3/3 — invented budgets for flagging). | E2, E3 (necessary information only) — no budgets are given there. | R10 |
| H11 | A semantic anchor omits the action; the user must infer it, which may preserve agency or lose meaning. | None. | R11 |
| H12 | Low / medium / high *semantic* density (nested component sets of one decomposition) are meaningful experimental conditions; the membership of each level is our choice. | E2 (necessary information), E3 (deliver necessary information first) — neither defines levels. | DR1–DR3 |
| H13 | A high-density *suggestion* (advice about the partner) and a ready-to-say *response* differ in their effect on agency. | E4 delivers example sentences, does not measure agency. | DR6 |
| H14 | Arrows read as direction/order, plain lines as association, dashed outlines as optional, overlap as sharing — as intended. | None (no interpretation study). | PR5 |
| H15 | Visual density (number of icons, relations, groups) does not determine how much is understood; a single familiar icon with a label may convey more than a three-icon flow. | E1c (familiarity and words-per-icon mattered, not icon count). | PR7 |

**Implementation decisions** are recorded in `docs/DECISIONS.md` D24.

## 4. Families

Each family lists: intended information · why it may suit · evidence · what remains hypothetical · expected limitations ·
proposed evaluation. Generation: *model words* (encode-v2) or *deterministic* (vocabulary + rules).

### A. Semantic anchor (`semantic_anchor`, model words)
- **Carries:** the referent only ("혼밥 경험"). Action omitted by design (R11).
- **May suit:** retrieval of a relevant idea without prescribing what to do; fewest words (E2: concise text).
- **Hypothetical:** that users infer an appropriate action; that it preserves agency.
- **Limitations:** the action and why the concept matters are lost — validation reports `action: omitted` for every
  anchor. The model often produced two joined concepts ("주도권, 실험 결과"; flagged).
- **Evaluate:** after a glance, ask participants what they would do; compare with the action cue on correct action
  recovery and self-reported ownership.

### B. Action cue (`action_cue`, deterministic)
- **Carries:** the social act(s) from a fixed 18-act vocabulary ("공감 · 경험 공유"); no topic.
- **May suit:** tells *what kind* of move without words; stable across turns (same act → same label).
- **Hypothetical:** that act labels are actionable without a topic.
- **Limitations:** referent always omitted; act labels are the model's choice in the decomposition, which differed
  from the suggestion category in 3–5 of 8–11 decompositions (EVALUATION §10).
- **Evaluate:** action recovery vs anchor; usefulness ratings at matched turns.

### C. Symbolic / pictographic (`symbolic`, deterministic; variants icon only / icon + label / icon + relation)
- **Carries:** action icon(s) via a fixed act→icon map (`planner.ACT_ICON`), a referent icon if the vocabulary has one,
  optionally a typed relation glyph.
- **Evidence:** E1/E1b — icons can reduce interruption *only* when familiar, unambiguous and dense; the authors call
  them less suitable for general-purpose content. Our vocabulary is open-ended conversation, i.e. closer to the
  unsuitable case.
- **Hypothetical:** every mapping's familiarity (marked `familiarity: untested` in the spec and the UI).
- **Limitations:** 7 of 11 suggestions in run 3 had no referent icon (abstract topics: "실험 방법", "주도권"), so the
  icon-only variant cannot carry the topic; R4 marks the family *caution* when qualifications are many.
- **Evaluate:** follow E1's procedure — recognition test, user-selected icons, icon-only vs icon+label, IRC measures.

### D. Relational cue (`relational`, model endpoint labels + deterministic type)
- **Carries:** source, typed relation, target: `A ⟷ B` for mutual types (similar experience, shared interest,
  contrast), `A ⟶ B` for directed ones (mapping, sequence, topic shift, question about, context return, response to).
  The direction comes from the relation-type table, never from the model.
- **Hypothetical:** H1; that the arrow conventions are read as intended.
- **Limitations:** endpoint labels from the model contained speaker codes ("B의 연구 관심사") in 4/8–4/11 designs and
  were sometimes paraphrases not found in the conversation (flagged). Relation types collapsed towards
  `shared_interest`; `cross_domain_mapping` never occurred in our runs.
- **Evaluate:** relation interpretation test (which way, what kind) with the same endpoints in text vs glyph.

### E. Question direction (`question_direction`, model words; only for question acts, R8)
- **Carries:** question *topic* ("부산 러닝 경험?") + question *intention* (act label); the fully worded question is
  the full-response baseline.
- **Limitations:** the model often wrote a full question instead of a topic (flagged invalid 1–2 per run).
- **Evaluate:** whether topic+intention leads to a question participants consider their own vs the worded baseline.

### F. Utterance scaffold (`scaffold`, model words)
- **Carries:** a partial opening (≤ 4 words, connective/particle ending; shared check with strategy-v2).
- **Hypothetical:** H9 — a scaffold may preserve more agency than a full response, or may increase verbatim adoption;
  `dictated_words` is reported; adoption is **not measured**.
- **Limitations:** thin or instruction-like openings ("공감해 봐") are not always caught.
- **Evaluate:** adoption rate (verbatim overlap of the first words) and perceived ownership vs anchor and full response.

### G. Full response baseline (`full_response`, model words; always marked baseline)
- **Carries:** a complete utterance. Under the project policy flag `no_exact_wording` it is reported as
  *contradicting* that constraint by design — it exists for comparison only.
- **Limitations:** the 7B model often produced descriptions of the action ("공감한다") or speaker codes; detected and
  shown as invalid/issue.

### H. Structured visual (`structured_visual`, deterministic layout from the relation type)
- **Layouts:** overlap (shared interest), experience link (similar experience, the only double arrow), contrast,
  mapping (dashed directed), sequence (2–3 steps), transition, question target, context return, response link. No
  generic three-node graph.
- **Hypothetical:** H1, H5; that layouts are read correctly at small sizes.
- **Limitations:** the most visual elements of all families (5–7); highest risk of exceeding device budgets.

### I. Pictorial (`pictorial`, deterministic two-person scene)
- **Carries:** the referent as an object icon placed by target/relation (near the partner, between both, near me) and
  the action icon in the user's speech bubble.
- **Supported only** when the referent maps to an imageable icon (R3); otherwise unsupported (7/11 in run 3).
- **Limitations:** a scene adds people and placement that the user must interpret; no evidence for scenes in the
  verified literature.

## 5. Semantic preservation (what the checks mean)

Components: action, referent, relation (if the decomposition has a valid one), constraints (deterministic categories:
policy flags `no_exact_wording`, `no_invented_experience`; model flags such as `no_assumed_emotion`), uncertainty (only
if the decomposition marks it essential). Each verdict names its **basis**: deterministic copy, allowlist mapping
(icon meaning untested → at most *partial*), relation-type implication, by design, keyword heuristic, lexical overlap,
typed-relation comparison, marker convention. *Essential lost* lists essential components that are omitted or
contradicted. A short cue may omit optional context; the checks never require it.

The optional model check (verify-v1) sees a text description of the spec, not the rendering, and is labelled a model
judgement. In run 1 it claimed a relation was absent when the decomposition had one, and it rated icon cues
"preserved" where the deterministic check says "partial" — one reason it is never used as ground truth. Researchers can
override each verdict; the automatic verdict stays visible and both are exported.

## 6. Attention and agency (properties, not predictions)

| Kind | Reported | Where |
|---|---|---|
| Measured technical property (from the spec) | words, characters, visual elements, relationships, spatial arrangement, dictated words | `properties()` |
| Measured in the browser | cue bounding box (px, % of the simulated frame), request→response→display latency | participant preview, card E |
| Design parameter | fade duration (600 ms), display time (8 s), replacement delay (1.5 s), device budgets | `deliverySchedule`, `DEVICES` |
| Predicted human factor (hypothesis) | e.g. "icons need interpretation", "scaffold dictates words" | inspector D, labelled |
| Research hypothesis | H1–H11 | this document |

Trade-offs are described, not scored: **comprehension** (can the suggestion be recovered — preservation verdicts are a
proxy at best), **attention** (counts and area only), **agency** (dictated words, constraint verdicts), **semantic
fidelity** (preservation). No ranking of families is computed.

## 7. Dynamic presentation

Preview behaviours: static, gradual appearance (opacity fade), progressive disclosure (anchor → action → essential
meaning, expanded by the user), contextual update (the previously locked suggestion's cue is replaced by the current
one), timed expiration (fade-out). E3 summarises studies in which gradual luminance reduced interruption of OHMD
notifications; whether this holds for conversational cues — which the user may *want* to notice — is untested, so the
preview defaults to static. With `prefers-reduced-motion` (or the "simulate" toggle) every transition is instant (same
states, no movement; the app-wide CSS rule also disables animations). The preview is a simulation in a browser frame,
not validated AR hardware.

## 8. What is not claimed

- That any family is more comprehensible, less distracting or more agency-preserving than another.
- That icon mappings, arrow conventions, the "?" uncertainty marker or scene placements are understood as intended.
- That valid JSON, passing checks or an attractive rendering indicates comprehension or usability.
- That the 7B model's decompositions are correct: they are inspectable and validated for grounding, not verified.

## 9. Proposed evaluation (future)

1. **Interpretation study** (no conversation): show each family for a locked suggestion; ask participants to state the
   suggested action, the referent and the relation; score against the decomposition (gives real "preservation").
2. **Dual-task study** with the IRC frame (E8) in a scripted conversation: interruption (perceived, TLX), reaction,
   comprehension, plus agency measures (ownership, verbatim overlap) for anchor vs action vs scaffold vs full response.
3. **Icon familiarity** following E1: recognition tests and user-selected icons before using any icon-only variant.
4. **Delivery** (static vs gradual vs progressive) only after 1–2, with speech-gap timing (E7) as a factor.

## 10. Encoding density, modality and linguistic granularity (§⑧, density-v3, picto-v2)

**Separation.** Four dimensions are separate fields of every representation, never one "cue type":
*semantic density* (which meaning components a cue intends to carry), *encoding modality* (text / icon only / icon +
text / text-free pictographic flow; the other visual families stay in ⑦), *linguistic granularity* (phrase / one
sentence / two sentences, plus the full-response baseline; text only — the icon + text label is a phrase; not
applicable to text-free conditions) and *delivery* (unchanged, participant preview).

**Operational definition.** Semantic density = a set of components of the locked decomposition (`density.components`):
low = {primary action}; medium = low + {referent, secondary action if any}; high = medium + {relation if valid, the
first observed (else inferred) claim as reason, uncertainty, essential statements, up to two not-prescribed /
constraint items} (≤ 8). Low ⊂ medium ⊂ high by construction (DR1–DR4). Text length, word count and sentence count are
*measured* next to it and are not part of the definition; word limits are request parameters (clamped ranges). This is
**not** Janaka et al.'s "encoding density" (E1c: words per icon); we do not reuse their term for our levels, and the
dashboard says so.

**Text realization.** Low = the decomposition's fixed act label (deterministic, e.g. "공감"; never a cut sentence). Medium
and high texts are written by ONE density-v3 call that receives the decomposition and a per-field component list — no
conversation turns — so every level is written for its own components. Checks (deterministic, labelled): phrase vs
sentence (incl. spoken endings such as "-자"), exact sentence counts, the second sentence must carry components the
first does not, prefix-of-a-denser-text (truncation-like; a complete shared first sentence is reported separately),
filler words, word limits, and *advice vs response*: quotes, a first-person opening, "당신" or a closing question make a
text a line the user would say → invalid (the full response is a separate baseline condition, DR6). Coverage per
component is a lexical heuristic (`basis: lexical_heuristic`), never "verified"; contradicted constraints
(`no_exact_wording`, `no_invented_experience`, `no_assumed_emotion`) are listed.

**Icon conditions.** Icon only and icon + text use the SAME glyphs (low: the action pictogram; medium: + referent
object, else + secondary-action pictogram). Icon + text adds the phrase of that density as its label and inherits that
phrase's form errors. Following E1c, icon-only is a condition of interest, not a recommendation; icons count as at most
*partially* carrying a component (their reading is untested).

**Pictogram vocabulary (picto-v2, `pictograms.PICTOGRAMS`).** 18 semantic entries — question, listening,
acknowledgment, empathy, personal experience, shared interest, connection, explanation, clarification, comparison,
topic transition, return to topic, uncertainty, collaboration, boundary, support, me, partner — each with a lucide asset,
intended meaning, known ambiguities and allowed contexts; familiarity `untested`. Concrete referents reuse the existing
topical icons (`ICONS` stays unchanged because it is part of explore-v5). Acts without a faithful pictogram (compliment,
repair) are unsupported — never substituted (a thumbs-up would read as agreement).

**Flow grammar.** Eight operators; the arrow is a meaning, not decoration:

| Operator | Drawing | Arrow | Chosen when |
|---|---|---|---|
| sequence | steps left→right | yes | declared order (`sequence`) or relation type sequence; every step needs an icon |
| direction | me → partner/object, action on the arrow | yes (from the actor) | default; question_about, topic_shift, response_to |
| return | curved arrow back to a faded earlier node | yes | return_topic act or context_return relation |
| clarification target | clarify glyph ⇢ object | yes (dashed) | clarify act; needs an object icon |
| connection | plain line, action above | no | similar_experience (partner's experience of X — my experience), cross_domain_mapping (direction not drawn, reported) |
| shared interest | two overlapping circles, object in the overlap | no | shared_interest; needs an object icon |
| contrast | heavy divider, no line | no | contrast |
| alternative | fork from a dot, both actions dashed | no | the decomposition explicitly names a choice ("또는", "중 하나"; heuristic) |

Modifiers: optional (dashed outline, joined by a dashed line, never an arrow), uncertainty (its own pictogram, not
"?"), faded (earlier). Visual density: medium = operator + core nodes; high = + optional secondary action and/or
uncertainty marker — if neither exists, high is unsupported rather than padded. Unsupported when the action has no
pictogram, more than one *essential* qualification exists (PR4), or the operator's required objects cannot be drawn;
ambiguous when the referent cannot be drawn. Everything not drawable (reason, conditions, statements) is listed as
omitted with its reason.

**Planning rules** (`density.RULES`, each labelled): empirical — PR1 (familiarity, words per icon; E1/E1c), PR2
(unrestricted vocabulary; E1b), PR3 (icons were studied with text; E1c); design hypotheses — DR1–DR3 (H12), DR6 (H13),
PR4 (H4), PR5 (H5, H14), PR7 (H15); implementation constraints — DR4 (same source, subsets, prefix check), DR5 (no
padding), DR7 (sentence count is a separate variable), PR6 (text-free means no letters, digits or punctuation glyphs;
verified on the rendered components).

**Not claimed.** That any density, modality or flow is more comprehensible, less distracting or more
agency-preserving; that the pictograms, arrows, dashes, overlaps or person conventions are read as intended; that
"included" means understood. Real-model findings: `docs/EVALUATION.md` §12.

**Manual evaluation (proposed).** (1) Pictogram recognition test for every vocabulary entry (open answer, then
multiple choice) before any icon-only use, following E1's procedure; (2) for one locked suggestion per scenario, show
each available cell for 2 s and ask participants to state action, referent and relation; score against the coverage
contract (yields real preservation); (3) compare low/medium/high text and icon + text vs icon only on that score and on
self-reported ownership, with the full response as baseline; (4) only then flows, including the operator conventions
(arrow vs line vs overlap vs dashed).

## References

- Chen, T., Batchelder, N. S., Liu, A., Smith, N. A., & Gollakota, S. (2025). LlamaPIE: Proactive In-Ear Conversation
  Assistants. *Findings of ACL 2025*, 13801–13824. https://doi.org/10.18653/v1/2025.findings-acl.710
- Janaka, N. (2023). Minimizing Attention Costs of Visual OHMD Notifications. *2023 IEEE ISMAR-Adjunct*, 136–140.
  https://doi.org/10.1109/ISMAR-Adjunct60411.2023.00036
- Janaka, N., Zhao, S., & Sapkota, S. (2023). Can Icons Outperform Text? Understanding the Role of Pictograms in OHMD
  Notifications. *CHI '23*. https://doi.org/10.1145/3544548.3580891
- McCrickard, D. S., Chewar, C. M., Somervell, J. P., & Ndiwalana, A. (2003). A model for notification systems
  evaluation—assessing user goals for multitasking activity. *ACM TOCHI* 10(4), 312–338. https://doi.org/10.1145/966930.966933
- Ofek, E., Iqbal, S. T., & Strauss, K. (2013). Reducing disruption from subtle information delivery during a
  conversation: mode and bandwidth investigation. *CHI '13*, 3111–3120. https://doi.org/10.1145/2470654.2466425 (abstract only)
- Tanveer, M. I., Lin, E., & Hoque, M. E. (2015). Rhema: A Real-Time In-Situ Intelligent Interface to Help People with
  Public Speaking. *IUI '15*, 286–295. https://doi.org/10.1145/2678025.2701386
- Yang, B., Guo, Y., Xu, L., Yan, Z., Chen, H., Xing, G., & Jiang, X. (2025). SocialMind: LLM-based Proactive AR Social
  Assistive System with Human-like Perception for In-situ Live Interactions. *Proc. ACM IMWUT* 9(1).
  https://doi.org/10.1145/3712286

Not verified and therefore not cited: Matthews et al. (glanceability), Iqbal & Bailey (interruption timing), NotiFade
(CHI EA 2023; download failed), the CHI 2022 paracentral paper (only its thesis summary was read).
