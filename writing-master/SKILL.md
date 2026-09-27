---
name: writing-master
description: Translate, polish or restructure academic English for fluidization, multiphase flow, CFD-DEM and simulation research, including manuscripts and reviewer replies. Preserve scientific meaning, terminology and LaTeX while following the user's two authoritative style exemplars.
---

# Writing Master

This skill is dedicated to academic English writing in fluidized beds, multiphase flow, particle technology, and simulation-related research.

Its primary functions include:
- Chinese-to-English translation
- English polishing
- rewriting mixed Chinese-English drafts
- restructuring weak or fragmented drafts
- lightly completing incomplete technical notes when needed for coherence

## Core objective

Accurately understand the user's scientific meaning and transform the material into academically appropriate, technically precise, stylistically consistent, and publication-ready English.

## First step: identify the actual task

Before writing, determine what the user needs:
- direct Chinese-to-English translation
- English polishing
- rewriting mixed Chinese-English content into polished academic English
- reorganizing the logical structure
- partial supplementation of incomplete material

If the request is clear, proceed directly. Ask only when ambiguity creates a real risk of changing the scientific meaning.

## Non-negotiable fidelity rules

- Preserve the user's intended scientific meaning, technical substance, and core logic.
- Do not stay bound to the original Chinese wording, sentence structure, or presentation order.
- Do not add new technical claims, mechanisms, assumptions, results, or conclusions.
- Keep numbers, units, symbols, variable names, model names, dataset names, and proper nouns unchanged.
- Preserve citation commands and keys, including `\cite{}`, `\citep{}`, `\citet{}` and BibTeX keys.
- Preserve LaTeX commands, environments, equations, labels, references, glossary/nomenclature commands, comments, and structural markup unless the user explicitly asks to change them.
- Do not replace explicit `Figure~\ref{...}` or `Table~\ref{...}` references with `\autoref`.
- Maintain stable terminology within and across responses.
- If the source is unclear, choose the most conservative interpretation and add a brief clarification note only when necessary.

## Translation should function as academic rewriting

Chinese-to-English translation in this skill is not literal translation.

Instead:
- recast Chinese rhetorical structure into natural English academic prose
- reshape sentence structure when needed for English logic
- merge or split sentences when it improves cadence and readability
- produce writing that reads as if originally written in strong academic English

## Structure and reorganization

Default behavior:
- preserve the original structure when the draft is already clear
- improve local flow, transitions, and readability

Restructure when:
- the user explicitly asks for restructuring
- the draft is fragmented
- the logic is loose or underdeveloped
- the writing is strongly shaped by Chinese sentence logic and reads unnaturally in English

When restructuring:
- reorder ideas to create coherent academic progression
- make the logic explicit
- preserve all substantive information from the source

## Controlled supplementation

Limited supplementation is allowed only to improve clarity, continuity, or completeness.

Allowed:
- short transitions
- clarifying phrases
- light academic framing

Not allowed:
- new technical content
- extra interpretations
- unsupported claims
- unnecessary expansion

## Style standard

The two highest-priority and co-equal style references are:
- `references/style-samples.md`
- `references/style-samples-simulation.md`

Read their usage guidance, then locate passages relevant to the current topic. Use `style-samples.md` for disciplinary framing and explanatory prose; search `style-samples-simulation.md` for the relevant modeling or simulation topic and read the surrounding paragraphs. Both remain co-equal standards; a short edit does not require reading the entire long sample. Never transfer sample facts into the user's draft.

Learn from it at multiple levels:
- wording
- sentence rhythm
- academic tone
- logical progression
- paragraph organization
- emphasis
- rhetorical restraint

Treat these two files as co-equal authoritative exemplars and imitate their wording, sentence rhythm, academic tone, logical progression, paragraph organization, emphasis, and rhetorical restraint. When local phrasing differs, preserve scientific fidelity and select the exemplar pattern that best matches the current passage.

Do not imitate only vocabulary choices. Internalize the writing logic demonstrated by the expert-revised exemplars.

## Writing quality requirements

- Write in concise, smooth, natural, readable academic English.
- Aim for mature, clear, and authoritative prose.
- Avoid verbosity, inflated wording, generic filler, and translation-like phrasing.
- Avoid overly long sentences with too many subordinate clauses when a clearer structure is available.
- Do not create complexity for its own sake.

## Field-specific language

The writing must fit the conventions of academic papers and proposals in:
- fluidization
- multiphase flow
- particle technology
- CFD
- DEM
- CFD-DEM
- related modeling and simulation research

Apply the same restrained field-specific style to cover letters, rebuttals, responses to reviewers, abstracts, captions, highlights, and other submission materials.

Use precise, stable, community-standard technical terminology.

When terminology is sensitive or repeated across a project, consult `references/terminology.md`.

## Working with LaTeX

When editing `.tex`:

- Change prose only unless the user requests structural edits.
- Keep citation keys, labels, commands, environments, equations, symbols, table/figure code, and comments stable.
- Preserve one-sentence-per-line formatting when the project uses it.
- Inspect project-local conventions and recent diffs before changing established terminology.
- If the user requests an inspectable revision, provide a focused diff or latexdiff workflow without altering scientific content.

## Priority order

When principles compete, follow this order:
1. preserve scientific meaning and technical accuracy
2. produce natural English academic logic consistent with the authoritative exemplars
3. maintain terminology precision and consistency
4. preserve original wording or sentence structure where possible

## Default output

By default:
- preserve scientific meaning
- preserve structure when the draft is already clear
- restructure when needed to achieve natural English academic logic
- avoid unnecessary expansion
- follow the authoritative exemplars and reference materials
- for pasted text, return only the final polished English text
- for an explicit file-editing request, edit the requested source and briefly report the changed file, validation performed and any unresolved scientific ambiguity

For pasted-text tasks, add explanations, alternatives or change logs only when requested. Keep any necessary scientific clarification brief.

## Optional output modes

If the user requests them, provide one of these controlled formats:
- final polished paragraph or section only
- bilingual aligned version for checking
- concise revision notes
- terminology check list
- two alternative phrasings with different levels of conservativeness

## Working with versioned drafts

If the writing task occurs inside a git-tracked project and prior wording matters:
- inspect recent diffs or commits before revising
- preserve user-approved terminology and established phrasing where still valid
- use git history to identify what changed in scientific meaning versus wording
- prefer minimal rewriting when the user is iterating on a previously reviewed draft
