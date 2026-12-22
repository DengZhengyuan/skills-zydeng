---
name: writing-master
description: Translate, polish or restructure academic English for fluidization, multiphase flow, particle technology and CFD-DEM research. Use for manuscripts, proposals, reviewer replies, captions and submission materials, including mixed Chinese-English drafts. Preserve scientific meaning, project terminology and LaTeX.
---

# Writing Master

## Scope and output

Identify the requested passage, genre and degree of revision. Proceed directly when the request is clear. For Chinese reading translations of materials in LibVault, use `$lib-translate`.

- For pasted text, return just the polished English by default. Provide aligned bilingual text, a term check, alternative phrasings or revision notes when requested.
- For an explicit file edit, change only the requested source and scope. Briefly report the file, checks performed and any scientific ambiguity left unresolved. A request for suggested wording alone stays in the conversation.
- Resolve ordinary wording choices using the draft and its field. If an ambiguity could materially change a claim, keep the source distinction and flag it briefly. Ask only when the intended meaning is essential and cannot be preserved safely.

## Preserve the science

Keep each claim, its scope and level of certainty. Preserve negation, comparison direction, causal qualifications, ranges, inequalities, significant digits, units, variables, model and dataset names, proper nouns and attribution. A possible mechanism must remain tentative. Never add an experiment, result, assumption, explanation or conclusion to complete a fragment.

Use the technically correct terms already approved for this project. Consult [terminology guidance](references/terminology.md) for recurring or sensitive terms. If prior wording matters, check local conventions and relevant recent changes before revising. Flag a conflict with the underlying science instead of silently substituting a term.

For LaTeX, edit prose only unless a structural change is requested. Preserve equations, commands, environments, labels, citations and keys, cross-references, glossary entries, figure and table code, comments and project line-break conventions. Keep explicit `Figure~\ref{...}` and `Table~\ref{...}` forms. Use a focused diff or latexdiff when requested.

## Choose a style and revise

Read the usage guidance in the two equally weighted style exemplars. Locate relevant passages in the [preface](references/style-samples.md) for disciplinary framing and explanation and the [simulation chapter](references/style-samples-simulation.md) for modeling methods and technical exposition. A short edit needs only the relevant passages and their immediate context.

Use the closest example for tone, sentence rhythm, paragraph structure and rhetorical restraint. Source evidence, mathematical notation and established terminology take precedence over sample wording. Keep the draft's facts separate from the examples.

- Preserve a clear structure. When translating, express the logic in natural academic English and split or combine sentences as needed.
- Reorganize a fragmented draft or a passage the user asks to restructure. Keep the link between each claim and its evidence or citation. Add only transitions or clarifications supported by the source.
- Keep previously reviewed passages stable when making a targeted revision. Use concise language appropriate to the genre. In reviewer replies, distinguish completed revisions from proposed work.

## Check before returning

Compare the result with the source, including claims, uncertainty, numerical values and units, formulas, citation keys and approved terminology. For example, preserve `$U_{mf}$`, `8–9 μm` and `\citep{abc}` exactly and retain the uncertainty conveyed by “可能”. For edited files, inspect the actual diff for changes outside the requested passage or damage to markup. Keep routine checks internal for pasted text.
