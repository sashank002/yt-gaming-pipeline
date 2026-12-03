# Developer guide

Technical documentation of the whole project: the `./vp` video pipeline (Python), the Remotion graphics, and
Pipeline Studio (FastAPI + React). Written for a developer who needs to read, debug and change any of it.

| Chapter | What it covers |
|---|---|
| [1. Overview](01-overview.md) | Folder layout, runtime stack, the end-to-end flow, design decisions and why |
| [2. Pipeline modules](02-pipeline.md) | Every Python module and function in `shared/scripts/`, with line numbers, inputs/outputs, the ffmpeg commands and the non-obvious lines |
| [3. Pipeline Studio](03-studio.md) | The app: every backend module/endpoint and every React component |
| [4. Data formats](04-data-formats.md) | Every JSON/text file the pipeline reads or writes, field by field, plus `config.yaml` |
| [5. Debugging](05-debugging.md) | How to inspect each stage, common failures and their fixes, test recipes |

Line numbers (`file.py:123`) refer to the code as of 2026-12-02. If they drift, search for the function name.
Rules that come from the channel owner (user rules) are marked **(user rule, date)** so you know which behaviour is
deliberate and must not be "fixed".
