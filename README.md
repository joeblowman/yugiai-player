# yugiai-player

`yugiai-player` is a headless AI opponent for EDOPro-style duel rooms. It connects to a duel host over the same network pattern used by `windbot`, defers legality and resolution to the `ygopro-core-yugiai` engine, and makes decisions by combining legal-action selection, contextual evaluation, and bounded planning.

## Setup

1. Create and activate a Python 3.11+ virtual environment.
2. Install the project in editable mode:

   ```bash
   python -m pip install -e .[dev]
   ```
3. Ensure the engine binding and protocol dependencies are available in your environment.

## Running the bot

Run the CLI against a duel room host and port:

```bash
python -m src.cli.main --host 127.0.0.1 --port 7911
```

The entry point is also available as:

```bash
yugiai-player --host 127.0.0.1 --port 7911
```

## Architecture overview

- `src/models/`: duel state, decision-point, and candidate-action models
- `src/engine/`: binding layer to the `ygopro-core-yugiai` engine
- `src/protocol/`: EDOPro/YGOPro room networking client
- `src/evaluation/`: scoring and ranking of legal actions
- `src/planning/`: bounded multi-step planning over legal action sequences
- `src/cli/`: bot lifecycle and command-line entry point

## Local validation

Run the full test suite from the repository root:

```bash
PYTHONPATH=src pytest -q
```
