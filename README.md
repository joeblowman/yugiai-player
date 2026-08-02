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

`yugiai-player` uses WindBot-style `Key=Value` launch arguments.

Connect to an already-hosted room:

```bash
python -m src.cli.main \
   Host=127.0.0.1 Port=7911 HostInfo= Version=13 name="[AI]Bot" Deck="Blue-Eyes"
```

Use the entry point directly:

```bash
yugiai-player Host=127.0.0.1 Port=7911 HostInfo= Version=13 name="[AI]Bot" Deck="Blue-Eyes"
```

### Self-host mode (`Host=self`)

Set `Host=self` to make `yugiai-player` launch `edopro-yugiai` in headless host mode, wait for `ROOM_STARTED`, then join `127.0.0.1:<Port>`.

Example:

```bash
yugiai-player \
   Host=self Port=7911 Name="[AI] Room" Password= Mode=single BestOf=1 \
   Version=13 name="[AI]Bot" Deck="Blue-Eyes"
```

Behavior contract:
- Required with `Host=self`: `Port`, `Name`, `Version`, `name`, and one of `Deck` or `DeckFile`
- Optional with `Host=self`: `Password`, `Mode`, `BestOf`, `ConfigFile`, `Hand`, `Chat`
- On host startup failure (`ERROR` event or early process exit), the CLI exits with a clear failure and does not attempt to connect

Notes:
- The spawned host command currently uses `--host-headless Name=<Name> Port=<Port> Mode=single BestOf=1` (and `Password` when provided).
- Set `YUGIAI_EDOPRO_BINARY` to override host binary discovery if needed.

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
