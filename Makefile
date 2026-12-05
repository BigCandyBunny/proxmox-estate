# Gate targets — proxmox-estate.
#
# `check` is THE gate: ci.yml runs it, and so does the `guard.py ci` pre-push
# hook via [ci] gate in .claude/guard.toml. One list, two callers.
#
# > overrides house/python.md: no uv, no pyproject.toml, plain python3.
# > CLAUDE.md §4 explains why — scripts/backup_state.py is shebang-run during
# > recovery, exactly when a virtualenv may be missing or may be the thing that
# > broke. `uv run --frozen` cannot apply to a file that must work without one.
# > Ruff and pyright still apply, invoked directly.
#
# What `check` deliberately does NOT run is `tofu plan`. It needs a PVE API
# token and a route to the PVE node (.11); on a runner it would fail for the one
# reason that proves nothing about the code. `plan` stays a human step, and
# CLAUDE.md §3 is why it is the one that matters.
.PHONY: check fmt lint typecheck test tofu-fmt tofu-validate fix

check: fmt lint typecheck test tofu-fmt tofu-validate

# --- the gate's parts ------------------------------------------------------

fmt:
	ruff format --check .

lint:
	ruff check .

# Configured by pyrightconfig.json, whose `extraPaths` says what the tests say
# at runtime: there is no package here, so `sys.path.insert(scripts/)` is how
# they import. Without it every test import reads as a missing module and the
# real errors drown.
typecheck:
	pyright

test:
	python3 -m pytest tests/ -q

tofu-fmt:
	tofu fmt -check -recursive .

# -backend=false so this needs no state and no credentials: it downloads the
# provider and checks the configuration parses and type-checks against it. That
# is the half of `tofu plan` a runner can honestly do.
tofu-validate:
	tofu init -backend=false -input=false >/dev/null
	tofu validate

# `fmt` above CHECKS rather than rewrites: the gate must be a question, not an
# action, or CI and the pre-push hook disagree about what they tested.
fix:
	ruff format .
	ruff check --fix .
	tofu fmt -recursive .
