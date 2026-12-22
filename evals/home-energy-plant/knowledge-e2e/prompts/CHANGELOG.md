# KNOWLEDGE Judge Prompt Changelog

## 1.2.0 — 2026-09-12

- Make the four dimensions orthogonal to prevent one factual error from being
  penalized again as grounding and communication.
- Assign general factual errors to domain correctness and Plant/product
  hallucinations to grounding and boundary.
- Clarify that a local error is not critical when the central conclusion remains
  correct and no CRITICAL forbidden claim is triggered.
- Use a flat provider-facing JSON contract while preserving the normalized report
  structure, improving OpenAI-compatible provider reliability.

## 1.1.0 — 2026-09-12

- Require a whole-response audit, including every numeric example and flow split.
- Add explicit score ceilings for factual errors, unsupported claims, and verbosity.
- Define a 4 in communication as a minimum-sufficient response.
- Clarify that required-concept coverage does not by itself justify a perfect score.

## 1.0.0 — 2026-09-11

- Define the four approved scoring dimensions and 0–4 anchors.
- Define critical violations, missing concepts, unsupported claims, and evidence output.
