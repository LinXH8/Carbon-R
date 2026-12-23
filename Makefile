# Every recipe runs against the project's named virtualenv, not a bare .venv.
export UV_PROJECT_ENVIRONMENT := .venv-carbon-r

# WeasyPrint loads pango/cairo/gdk-pixbuf through dlopen. On this machine they are present
# via Homebrew, but anaconda shadows /opt/homebrew/lib on the dyld search path, so the load
# fails with "cannot load library 'libpango-1.0-0'". Exported here rather than hacked into
# the code, so `make docs` works in a fresh shell. Harmless on Linux/Docker.
export DYLD_FALLBACK_LIBRARY_PATH := /opt/homebrew/lib

.PHONY: help install run test lint fmt seed seed-desnz verify-desnz seed-epa verify-epa embed-epa embed-index eval-suggest eval-ledger-total spend-key eval-spend eval-ledgers ledgers docs docs-plan models db-up db-down check eval eval-block1 agent-smoke flow-10 flow-scope1 flow-block2 eval-scenarios eval-report scenarios eval-scenarios-e2e eval-holdout ingest-methodology eval-retrieval ingest-peer seed-peer hooks leak-check mcp

help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | sed 's/:.*## /\t/' | expand -t20

install:  ## Create .venv-carbon-r and install all dependencies, and the git hooks
	uv sync
	git config core.hooksPath .githooks

hooks:    ## Point git at .githooks: the pre-push leak check blocks a push that leaks a peer figure
	git config core.hooksPath .githooks

leak-check:  ## Real peer figures only in the verified file: commits since origin/main + working tree
	uv run python scripts/draft_peer_disclosures.py leak-check

run:      ## Serve the API on :8000 with reload
	uv run uvicorn carbon_r.main:app --reload

mcp:      ## Serve the tools over MCP on stdio (what Claude Desktop starts); see README "MCP server"
	uv run python -m carbon_r.mcp_server

test:     ## Run the test suite
	uv run pytest -q

lint:     ## Check formatting and lint rules
	uv run ruff check .
	uv run ruff format --check .

fmt:      ## Apply formatting and autofixable lint rules
	uv run ruff format .
	uv run ruff check --fix .

check: lint test  ## Everything CI will run

seed:     ## Load emission factors into DATABASE_URL (idempotent)
	uv run python scripts/seed_factors.py

seed-desnz:  ## Load UK DESNZ fuel factors into DATABASE_URL (idempotent)
	uv run python scripts/load_desnz_factors.py

seed-epa:  ## Load US EPA supply-chain factors (spend-based Scope 3) into DATABASE_URL (idempotent)
	uv run python scripts/load_epa_factors.py

seed-peer:  ## Load the verified peer figures (data/peer_disclosures_verified.json) (idempotent)
	uv run python scripts/peer_disclosures_file.py load

verify-desnz:  ## Re-read the DESNZ workbooks and diff them against the loader's literals
	uv run python scripts/load_desnz_factors.py --verify

embed-epa:  ## Embed the EPA category names for match_factor_category (idempotent; needs OPENAI keys)
	uv run python scripts/embed_factor_categories.py

spend-key:  ## Export the hand-labelled spend worksheet to the committed answer key
	uv run python scripts/export_spend_key.py

eval-suggest:  ## Suggest-and-confirm eval on the seen items (develop); the final set is gated
	uv run python scripts/eval_suggest.py --split seen

eval-ledger-total:  ## Ledger total under suggest-and-confirm with a perfect and a lazy scripted user; needs keys + poppler
	uv run python scripts/eval_ledger_total.py

embed-index:  ## Embed the Census NAICS index terms for category suggestion (resumable; needs OPENAI keys)
	uv run python scripts/embed_index_terms.py

verify-epa:  ## Re-read the EPA CSV and diff it against the loader's literals
	uv run python scripts/load_epa_factors.py --verify

docs:     ## Generate the synthgen v1 set + answer keys into data/generated/synthgen_v1/
	uv run python scripts/generate_docs.py

eval-spend:  ## Spend-matching eval on the dev split; needs embedded categories + keys
	uv run python scripts/eval_spend.py --split dev

eval-ledgers:  ## Purchase-ledger eval on the dev split (reading, categorising, total); needs keys + poppler
	uv run python scripts/eval_ledgers.py --split dev

ledgers:  ## Generate the synthetic purchase ledgers (PDF + answer key) from the spend key
	uv run python scripts/generate_ledgers.py

docs-plan:  ## Print the v1 quirk x tier table and pre-render checks; writes nothing
	uv run python scripts/generate_docs.py --plan

models:   ## List model ids available to OPENAI_API_KEY
	uv run python scripts/list_models.py

db-up:    ## Start local Postgres (only if not using a hosted database)
	docker compose up -d db

db-down:  ## Stop local Postgres
	docker compose down

eval:     ## Score extraction and the pipeline on synthgen v1 (holdout excluded)
	uv run python scripts/eval_extraction.py

# The held-out layout d: scored ONCE, as the block's last measurement, and never tuned on.
eval-holdout:  ## Score only the held-out layout (Block 3, once; never while tuning)
	uv run python scripts/eval_extraction.py --holdout-only

eval-block1:  ## Score the Block 1 set (data/generated/<kind>/clean), as Block 1 measured it
	uv run python scripts/eval_extraction.py --root data/generated

# Company-year scenarios (Tier 2 Block 3). Calculation level: no model call, no generated
# files needed - the documents are built in memory from the generator.
eval-scenarios:  ## Score Makan Mates + 20 variations at calculation level (0 model calls)
	uv run python scripts/eval_scenarios.py

# Tier 3 Block 3: the saved report and questionnaire draft, at calculation level (0 model calls).
eval-report:  ## Score report totals, citations, questionnaire figures and tax note on 21 scenarios
	uv run python scripts/eval_report.py

scenarios:  ## Render the 21 company-year scenarios to data/generated/scenarios/
	uv run python scripts/generate_scenarios.py

eval-scenarios-e2e:  ## Base, missing-month and estimated scenarios THROUGH extraction (model calls)
	uv run python scripts/eval_scenarios.py --end-to-end

# Methodology RAG (Tier 2 Block 4). Local only: the GHG Protocol PDFs are git-ignored and
# may not be redistributed, so neither target runs in CI.
ingest-methodology:  ## Chunk + embed the GHG Protocol standards into document_chunks (idempotent)
	uv run python scripts/ingest_methodology.py

eval-retrieval:  ## Score methodology retrieval on the dev split (hit@k, both refusal levels)
	uv run python scripts/eval_retrieval.py --split dev

# Peer reports (Tier 2 Block 4 Part B). Local only, like the methodology corpus: the reports
# are the issuers' copyright and git-ignored. Run with --preview first (see the script).
ingest-peer:  ## Chunk + embed the 14 peer reports into document_chunks (idempotent)
	uv run python scripts/ingest_peer.py

# The three targets below ran on the Block 1 set (data/generated/<kind>/clean) until Tier 2
# Block 5, when its schema_version 1 answer keys no longer validated. They now run on
# synthgen v1, whose same ids keep the same intent (checked: elec_001-005 are 2024 bills,
# elec_010-018 are 2025 bills, lpg_001 is a Dec 2024 invoice with no published factor).
agent-smoke:  ## End-to-end flow check of /upload + /chat on 5 bills (NOT an accuracy measurement)
	uv run python scripts/agent_flow_check.py

# Ten documents chosen to span both factor years, so the factor-year substitution
# disclosure is actually exercised: the first five bills fall in 2024 and never hit it; the
# last five are 2025 bills, which take EMA's 2024 factor and must say so.
flow-10:  ## Flow check on 10 bills across both factor years (NOT an accuracy measurement)
	uv run python scripts/agent_flow_check.py --docs \
	  elec_001,elec_002,elec_003,elec_004,elec_005,elec_010,elec_013,elec_016,elec_017,elec_018

# One document per kind, chosen to exercise what Block 1 added: the kg->tonnes conversion
# (lpg_004), a two-product total the model must not compute (fuel_001), and a supply period
# with no published factor, where the honest answer is no figure at all (lpg_001).
flow-scope1:  ## Flow check across all three kinds incl. a refusal (NOT an accuracy measurement)
	uv run python scripts/agent_flow_check.py --docs elec_001,lpg_004,lpg_001,fuel_001

# Four synthgen v1 documents, none on the held-out layout: elec_068 crosses 31 Dec 2023, so
# its two lines take two DIFFERENT published EMA factors (2023 0.412, 2024 0.402) - a
# 2025/26 bill would fall back to 2024 on both halves and show one factor twice; elec_056
# prints MWh; lpg_029 carries a balance forward and a 50 kg credit that must not reduce the
# 600 kg delivered; fuel_012 is a hard-tier phone photo.
flow-block2:  ## Flow check on v1: cross-year, MWh, balance forward, hard photo (NOT accuracy)
	uv run python scripts/agent_flow_check.py --docs elec_068,elec_056,lpg_029,fuel_012
