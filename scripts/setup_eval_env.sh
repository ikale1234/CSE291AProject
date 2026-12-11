#!/usr/bin/env bash
# Creates .venv-eval: an isolated environment for the evaluation client (AgentDojo + its dependencies).
# It is separate from the environment vLLM runs in, so AgentDojo's dependencies (openai, pydantic, anthropic,
# cohere, google-genai, langchain, ...) can never change vLLM's packages. The client only talks to vLLM over HTTP.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Pick a Python >= 3.10: $PYTHON if set, otherwise the first one found (3.12 preferred).
if [ -z "${PYTHON:-}" ]; then
    for candidate in python3.12 python3.11 python3.10 "$HOME/vllm-env/bin/python" python3; do
        if command -v "$candidate" >/dev/null 2>&1 &&
           "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
            PYTHON="$candidate"
            break
        fi
    done
fi
PYTHON="${PYTHON:-python3}"
echo "Using $PYTHON ($("$PYTHON" --version 2>&1))"

"$PYTHON" -c 'import sys; assert sys.version_info >= (3, 10), f"Python >= 3.10 needed, found {sys.version}"'
if ! "$PYTHON" -m venv .venv-eval; then
    echo "Could not create a venv. On Ubuntu: sudo apt-get install -y python3-venv; on Amazon Linux: sudo dnf install -y python3.12 (or set PYTHON=/path/to/python3)." >&2
    exit 1
fi
.venv-eval/bin/pip install --quiet --upgrade pip
.venv-eval/bin/pip install --quiet -e ./agentdojo
.venv-eval/bin/pip install --quiet pillow
.venv-eval/bin/python -c "import agentdojo, openai, PIL; print('Evaluation environment ready: .venv-eval')"
