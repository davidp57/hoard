# Hoard — Contexte projet

## Origine du projet (le *pourquoi*)

Application créée pour remplacer **nPlayer** (iPad, accès SMB au NAS) sur un
**laptop Windows 11 tactile**.

Le besoin non couvert par les outils existants (PotPlayer, Jellyfin, Plex, Kodi) :
- Browser de **filesystem brut** (pas une bibliothèque avec métadonnées).
- **État de lecture visible dans la liste** : non vu / en cours (% + barre) / vu.
- **Gestion de fichiers intégrée** : déplacer, supprimer, organiser.
- **Gestes tactiles** sur le player.
- Tout dans **une seule interface web**, accessible depuis le laptop ET l'iPad.

Ce contexte guide les arbitrages produit : on privilégie toujours l'usage
« je parcours mes fichiers et je reprends ma lecture » plutôt que la logique
bibliothèque/métadonnées des media centers classiques.

## Infrastructure NAS (contexte de déploiement)

- **NAS** : Synology avec DSM ; chemin média `/volume1/downloads` → monté `/media` dans le container.
- **Docker** géré via **Portainer**, derrière le reverse proxy de DSM.
- Cible matérielle : NAS basse puissance → d'où le mode transcodage audio-only et le souci de ne pas saturer le CPU.
- Le détail de l'hébergement (image déployée, réglages de la pile, pièges) est dans le wiki : voir *Wiki des projets*.

---

## Language rules

- **Code and comments**: English only.
- **Communication with the user**: French only.
- **Documentation**:
  - User-facing docs (`user-guide`, `installation`, `getting-started`): **French + English** (paired files `*.fr.md` / `*.en.md`).
  - Developer / technical docs: **English**.
  - `CHANGELOG.md`, backlog, release notes: **French**.
- Update relevant docs in the **same commit** as the code change.

---

## Project Overview

**Hoard** 🐦 is a self-hosted media browser and video player for a Synology NAS.
Core features: filesystem browser (raw, no metadata library), watch progress tracking (seen / in progress / unseen), integrated HTML5 player with touch gestures, file management (move, delete), configurable settings with optional PIN lock.

## Tech Stack

| Layer        | Technology                                              |
|-------------|----------------------------------------------------------|
| Backend     | Python 3.12+, FastAPI, uvicorn                           |
| Database    | SQLite (via native `sqlite3` — no ORM)                   |
| Frontend    | Vanilla HTML/CSS/JS — single file `frontend/index.html`  |
| Deployment  | Docker Compose (Synology NAS target)                     |
| Testing     | pytest + httpx                                           |
| Linting     | ruff (lint + format)                                     |

## Development Principles

### Code Quality

- **Code language**: All code (variables, functions, comments, commit messages) MUST be in **English**.
- **Linting**: `ruff` is the single tool for linting AND formatting Python code. Zero warnings policy.
- **No mypy** — the project is untyped by design (simplicity first).
- **No build step** — the frontend is a single `index.html` file; no bundler, no framework.
- **VS Code integration**: ruff and Pylance report errors directly in VS Code. Fix all reported issues before considering code complete.

### Documentation

Documentation must be kept up to date with every code change. Update in the **same commit** as the code.

| Document | Language | Location | Trigger |
|---|---|---|---|
| User docs (user-guide, installation, getting-started) | **FR + EN** | `docs/*.en.md` / `docs/*.fr.md` | Feature added or modified |
| Developer / technical docs | **EN** | `docs/developer.en.md` | Architecture or API changed |
| `CHANGELOG.md` | **FR** | root | Every PR merged into `develop` |
| `docs/changelog-user.fr.md` | **FR** | `docs/` | Every user-visible feature or fix |
| `.backlog/` (PRD + tickets) | **FR** | `.backlog/<LOT-ID>/` | Ticket created, progressed, or completed |
| `ROADMAP.md` | **EN** | root | Lot completed, planned, or reprioritised |

`docs/changelog-user.fr.md` is the end-user changelog (no jargon, plain French). Keep it in sync with `CHANGELOG.md` for every version.

### Architecture Rules

- **Backend** (`backend/main.py`):
  - Everything lives in a single file — keep it that way unless complexity forces a split.
  - Routes are thin; helper functions handle logic.
  - All DB access goes through the `get_db()` context manager (returns a `sqlite3.Connection`).
  - Use Pydantic models for ALL POST request bodies.
  - `safe_path()` MUST be called on every user-supplied path to prevent path traversal.
  - Configuration via environment variables (`MEDIA_ROOT`, `DB_PATH`, `PREDEFINED_FOLDERS`).

- **Frontend** (`frontend/index.html`):
  - Single file — inline CSS and JS. No external dependencies beyond what the browser provides natively.
  - Global `cfg` object holds all settings loaded from `/api/settings` at startup.
  - Touch gesture constants come from `cfg`, never hardcoded.
  - Sizes are written in `rem`, never `px` (BL-137): the root font size is the
    interface's one scale and grows with the viewport past 1920x1080. Only 1-2px
    hairlines and media query breakpoints stay in `px`.
  - `localStorage` holds **device-local settings only**, and nothing else: today
    `volume`, `sbs_global` (the whole-interface side-by-side toggle, PAD-SBS-UI)
    and `gamepad_profile` (standard or Steam Frame right hand only, PAD-PROFILES:
    picking it on the Frame must not change the Deck's pad — David, 2026-11-05)
    and `fpx_handoff` (play in FramePlayerX, FEAT-FPX-HANDOFF: only the headset
    hands off).
    Everything else is in the backend DB, because every other setting is meant to
    follow the user from the laptop to the Deck. A setting belongs here when
    following would be wrong — the Deck with XR glasses wants side-by-side, the
    iPad must not inherit it — or when it has to be readable before the settings
    are loaded, as the PIN screen requires. Adding another one is a decision, not
    a convenience.

- **Database** (SQLite, native `sqlite3`):
  - Schema is created on startup via `init_db()` — no migration tool.
  - Tables: `progress` (watch state), `settings` (key/value), `quick_folders`.
  - Never use raw string concatenation for SQL — always use parameterised queries.

### Project Structure

```
hoard/
├── .github/
│   ├── copilot-instructions.md    # GitHub Copilot instructions (mirror of this file's rules)
│   └── workflows/
│       ├── ci.yml                 # Lint + tests on every push/PR
│       └── docker-build.yml       # Build Docker image on main / develop / tags
├── pyproject.toml                 # pytest + ruff config
├── requirements-dev.txt           # Dev dependencies (fastapi, uvicorn, pytest, httpx, ruff)
├── Dockerfile
├── docker-compose.yml             # Production (Synology)
├── docker-compose.dev.yml         # Dev override (hot-reload + local volume)
├── backend/
│   ├── main.py                    # All backend logic (FastAPI)
│   └── requirements.txt
├── frontend/
│   └── index.html                 # Entire UI (inline CSS + JS)
├── tests/
│   ├── conftest.py                # pytest fixtures + env isolation
│   └── test_api.py                # API tests via httpx.AsyncClient
├── .backlog/                      # Per-lot backlog (scope + status), agent-maintained
│   ├── README.md                  # Lot index (active + archived)
│   ├── <LOT-ID>/PRD.md + tickets/ # Active lots
│   └── archive/<LOT-ID>.md        # Completed lots (compact)
├── docs/                          # Documentation (EN + FR paired files)
│   ├── user-guide.en.md / user-guide.fr.md
│   ├── installation.en.md / installation.fr.md
│   ├── developer.en.md / developer.fr.md
│   ├── getting-started.en.md / getting-started.fr.md
│   ├── agents/                    # Per-repo skill config (issue-tracker, triage-labels, domain)
│   └── adr/                       # Architecture decision records
├── dev-media/                     # Local test media (gitignored)
├── CLAUDE.md                      # This file — project context + full instructions
├── ROADMAP.md
└── README.md
```

### Git safety rules

- **Never switch branches** (`git checkout`, `git switch`) without asking the user first.
- **Never push** to any remote without explicit user confirmation.
- **Never force-push**, reset hard, or delete branches without explicit user confirmation.
- Always confirm the current branch with `git branch` before committing if there is any doubt.

### Commit workflow

When the user asks to commit, follow these steps **in order** before creating the commit:

1. **Tests** — verify existing tests still pass; add or update tests for all new/changed backend behavior.
2. **Quality checks** — run all checks and fix all issues before proceeding:
   - `ruff check .`
   - `ruff format --check .`
   - `python -m pytest tests/`
3. **Documentation** — update relevant `docs/*.en.md` and `docs/*.fr.md` files if the change affects user-facing behavior or architecture.
4. **CHANGELOG** — add an entry under `## [Unreleased]` in `CHANGELOG.md` describing the change.
5. **Commit** — stage all modified files (code + tests + docs + CHANGELOG) and commit in one clean commit following **Conventional Commits** with scope:
   - `feat(player): add 4-level seek keyboard shortcuts`
   - `fix(api): correct path traversal guard on move endpoint`
   - `chore(deps): upgrade uvicorn to 0.34`
   - `docs(user-guide): document touch gesture zones`
   - `test(api): add seek settings defaults test`

### PR preparation workflow

When the user asks to prepare a PR, follow these steps in order:

1. **Tests** — verify existing tests still pass; add or complete tests for all new/changed behavior.
2. **Documentation** — verify and update all relevant docs (EN + FR).
3. **Quality checks** — run ruff check, ruff format --check, pytest; fix all issues.
4. **Temporary PR description** — create a temporary markdown file (`.github/pull_request_description.md`) to help the user fill in the PR on GitHub. This file must **not** be committed.
   - The PR description **must be written in English**.
   - Keep it **concise**: one short summary paragraph + a bullet list of key changes.
5. **Commit** — one clean commit. Do **not** commit the PR description file.

### Release workflow

When the user asks to do a release, follow these steps in order:

1. **Propose a version number** — suggest a semver version based on the changes since the last release, and ask the user to confirm before proceeding.
2. **Write release notes** — draft concise, user-focused release notes **in both English and French**.
   - Structure: short intro sentence + bullet list of notable changes. No technical jargon.
   - Present them to the user for confirmation before continuing.
3. **Bump version** — update `version` in `pyproject.toml`.
4. **CHANGELOG** — move all entries from `## [Unreleased]` to a new `## [vX.Y.Z] - YYYY-MM-DD` section.
5. **Quality checks** — run ruff + pytest; fix all issues before proceeding.
6. **Commit** — one clean commit: `release: vX.Y.Z`.
7. **Tag** — create an annotated git tag `vX.Y.Z`.
8. **Push** — ask the user before pushing the commit and tag to GitHub.

### Commands

> **Version policy** (clarified 2026-09-21): bump the **patch** version in
> `pyproject.toml` autonomously, as step 8 of the per-change checklist below —
> that is routine bookkeeping. **Minor and major bumps need the user's explicit
> confirmation**: they say something about the release, and that is their call.
> Previously this read "never change the version unless the user has confirmed
> it", which flatly contradicted the checklist and left no workable reading.

```bash
# Install dev dependencies
pip install -r requirements-dev.txt

# Run tests
python -m pytest tests/ -v
python -m pytest tests/ --cov=backend    # with coverage

# Lint + format
ruff check .
ruff format .
ruff format --check .                    # CI check (no writes)

# Dev server (activate venv first)
$env:MEDIA_ROOT = "d:\path\to\videos"
$env:DB_PATH    = "$env:TEMP\hoard_dev.db"
uvicorn backend.main:app --reload --port 8000
# → http://localhost:8000

# Docker
docker compose up --build               # Build & run
docker compose up -d                    # Run detached
docker compose -f docker-compose.dev.yml up  # Dev with hot-reload
```

### Naming Conventions

| Element            | Convention        | Example                   |
|-------------------|-------------------|---------------------------|
| Python files      | snake_case        | `main.py`                 |
| Python functions  | snake_case        | `safe_path()`             |
| Python constants  | UPPER_SNAKE_CASE  | `MEDIA_ROOT`              |
| Private helpers   | `_` prefix        | `_read_all_settings()`    |
| JS functions      | camelCase         | `toggleVideoFit()`        |
| JS globals        | camelCase         | `cfg`, `currentFile`      |
| CSS ids/classes   | kebab-case        | `#pin-screen`, `.ctrl-btn`|
| API endpoints     | kebab-case        | `/api/quick-folders`      |
| DB tables         | snake_case        | `quick_folders`           |
| DB columns        | snake_case        | `updated_at`              |
| Test files        | `test_` prefix    | `test_api.py`             |

---

## Git workflow

This project follows **Git Flow**:

- `main` — production-ready releases only
- `develop` — integration branch, always deployable
- `feature/*` — new features branched from `develop`
- `fix/*` — bug fixes branched from `develop`
- `hotfix/*` — urgent fixes branched from `main`
- `release/*` — release preparation branched from `develop`

Never commit directly to `main` or `develop`.

**One exception, agreed 2026-09-21: backlog work may be committed straight to
`develop`.** This covers everything under `.backlog/` — PRDs, tickets, status
changes, the lot index, archiving. These artifacts carry no code, break no
build, and gating them behind a branch and a PR costs more than it protects.
Anything else — code, tests, docs, `ROADMAP.md`, ADRs — still goes through a
feature branch.

### Branch naming

```
feature/short-description
fix/short-description
hotfix/short-description
release/x.y.z
```

### Multi-PC workflow

Before starting any work on a branch:

```powershell
git pull --rebase
```

This avoids non-fast-forward push rejections. If a push is rejected, always use `git pull --rebase` (not `git merge`) before retrying.

---

## Per-change checklist

After every change (feature, fix, refactor), before committing:

1. Add or update tests for changed behavior.
2. Run the full quality gate (`ruff check .`, `ruff format --check .`, `pytest`).
3. Zero errors in VS Code (ruff, Pylance).
4. Update `CHANGELOG.md` (in **French**, under `## [Unreleased]`).
5. If user-visible: update `docs/changelog-user.fr.md`.
6. Update the relevant `.backlog/<LOT-ID>/` PRD/ticket `Status:` and `.backlog/README.md` if the change closes or advances a ticket.
7. Update relevant user docs (EN + FR) or developer docs (EN).
8. **Bump the patch version** in `pyproject.toml` (e.g. `1.2.3` → `1.2.4`).

---

## Project planning

### Backlog

The backlog lives under `.backlog/` (one directory per active lot, compact archive
files for completed lots). It is the source of truth for **scope and status**.
Artifacts are written in **French**. See `docs/agents/issue-tracker.md` for the full
convention and `.backlog/README.md` for the lot index.

- Active lot = `.backlog/<LOT-ID>/PRD.md` + `tickets/<NN>-<slug>.md` (numbered in
  dependency order, blockers first). LOT-IDs are semantic, uppercase (e.g. `FEAT-ADVANCED`).
- Ticket IDs keep the historical `BL-NNN` scheme (referenced in commits, CHANGELOG,
  ROADMAP, docs).
- Single `Status:` vocabulary (⬜ ready · 🔄 in-progress · 🧑 waiting-human ·
  ✅ done · 🚫 wontfix) — see `docs/agents/triage-labels.md`.
- **No estimations**: no time estimates, no calibration table, no `Est.`/`Prio`
  columns (project decision).
- One branch / one PR per lot.
- Completed lots older than 3 days → compact into `.backlog/archive/<LOT-ID>.md` and
  add a row to `.backlog/README.md`.

### Roadmap

`ROADMAP.md` tracks the delivery plan (**sequencing** source of truth). Every lot with
an agreed target version appears there:
- Functional lots: one subsection per feature with detail.
- Technical lots: one-line summary.

Update after completing a lot, planning new lots, or changing priorities.

---

## Wiki des projets

Règles du wiki, version 2026-12-28c.
David tient un wiki privé de tous ses projets : dépôt `davidp57/wiki-projets`, clone habituel `D:\dev\wiki-projets`.
Ces règles sont aussi dans son `CLAUDE.md`, section « Règles de gestion imposées aux sessions de projet ».

- **Trouver les pages** : `grep -rl "davidp57/hoard" wiki/projets` (en-tête `depots:` ; il peut y en avoir plusieurs). Si rien ne sort, le dire à David dès le début et lui proposer une page faite depuis `wiki/projets/_modele/index.md`, `depots:` renseigné. Ne la créer qu'avec son accord.
- **Au début** : `git pull` sur le wiki. Si ses règles sont plus récentes que la version notée ici, le dire et proposer la mise à jour. Lire les pages du projet ; ouvrir une doc ou une page de `wiki/sujets/` seulement si son `resume:` touche au travail du jour. Rappeler à David ce qui, dans « À faire », est en retard, bloqué ou lié à sa demande.
- **À la fin**, seulement si une décision a été prise, si quelque chose de réutilisable a été appris ou si « À faire » a changé : mettre à jour la page (ou une doc, ou un sujet), ajouter une ligne à `log.md`, `git pull --rebase`, push sur `main` (permis pour le wiki, malgré les *Git safety rules*). Sinon, ne rien écrire.
- **Ce qui va dans ce dépôt** : lots, bugs, essais d'un ticket et décisions d'un lot dans `.backlog/` et les issues GitHub ; séquencement dans `ROADMAP.md` ; architecture dans `docs/` et `docs/adr/`. Le wiki y renvoie en une ligne, sans recopier.
- **Ce qui va dans le wiki** : ce que David doit faire lui-même hors ticket (décider d'une release, répondre à une issue, confirmer un usage), les décisions qui dépassent un lot, l'hébergement réel, les constats sur ses appareils.
- **Forme** : `type:` et `resume:` (une phrase) sur toute page ; page d'entrée d'environ 100 lignes, détail dans `docs/`. « À faire » est une liste simple, sans numéro ni date. « État » reste stable : ni version, ni nombre de tickets, ni date de release. Avant de committer le retrait d'une ligne de « À faire », dire pourquoi à David (fait, ticket, obsolète) et créer le ticket manquant si l'idée est à garder. Ne pas modifier `index.md` à la racine : il est généré.
- **Fond** : le code, le README et les tickets font référence. Une règle DCS non évidente porte un statut (`etabli`, `suppose`, `contredit`), sa vérification, la version de DCS et la date. Aucun secret, pas de journal de session brut.
- **Ce dépôt est public, le wiki est privé** : ne rien recopier du wiki ici.

---

## Agent skills

Per-repo config that makes the Matt Pocock engineering skills (`to-prd`, `to-issues`,
`triage`) aware of this repo's backlog at runtime. The skills stay globally installed
and unmodified.

- **Issue tracker** — lots/PRDs/tickets under `.backlog/<LOT-ID>/` (active) and
  `.backlog/archive/<LOT-ID>.md` (completed). See `docs/agents/issue-tracker.md`.
- **Triage labels** — single `Status:` vocabulary mapped to Matt's roles. See
  `docs/agents/triage-labels.md`.
- **Domain docs** — single-context: `CLAUDE.md` + `docs/adr/`. See `docs/agents/domain.md`.

---

## Communication

Réponses **en français**, concises et directes (le code et les commentaires restent
en anglais — voir *Language rules* ci-dessus).
