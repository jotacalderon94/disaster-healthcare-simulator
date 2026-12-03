# Repository instructions for AI coding assistants

Before substantial work, read [`docs/dev-status.md`](docs/dev-status.md) and the relevant detailed documentation and implementation. Check Git status and the current branch before editing, identify active work that could conflict, and preserve other developers' changes.

- Keep changes scoped. Avoid unrelated refactoring and preserve backward compatibility unless a breaking change is explicitly agreed.
- Never commit credentials, private environment files, virtual environments, or raw datasets without explicit approval. Keep private inputs ignored.
- Distinguish observed data from modeling assumptions. Never invent medical, scientific, or dataset claims. Document new assumptions, formulas, sources, and limitations.
- Add or update relevant automated tests when changing behavior. Report tests actually run and their results; do not imply unrun validation.
- After meaningful changes, update `docs/dev-status.md`; update `data/DATASETS.md` when adding or changing datasets.
- Report unresolved issues and decisions made without explicit instructions.
- Never automatically commit, push, merge, or rewrite Git history unless instructed.

Before and after work, follow the shared memory maintenance protocol in `docs/dev-status.md`. Preserve the frontend-specific instructions in [`frontend/AGENTS.md`](frontend/AGENTS.md) when working in the frontend.
