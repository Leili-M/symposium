# Symposium

Multi-agent AI system that researches any topic and turns it into a fact-checked, two-host podcast with cited sources and natural voices.

You type a topic. A team of agents researches it from several perspectives, writes a
host-and-expert conversation grounded in the sources, checks every claim, and voices it
as a natural two-person dialogue. The output is an MP3, a script with a source for every
claim, per-line timings and show notes.

> Status: in development (University of Oulu, AI Engineering final project, December 2026).
> See [HANDOFF.md](HANDOFF.md) for the current state and [docs/PLAN.md](docs/PLAN.md) for the plan.

## How it works

Symposium uses supervisor orchestration: a Producer agent calls specialist agents as
tools and decides the next step from their results (for example, revise the script or
research a gap first). Inside that loop the stages run in order, segments are written
and checked in parallel, and the Fact-Checker sends flagged lines back to the Writer. See
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the diagram and how each part maps to
the orchestration patterns.

| Agent | Model | Job |
|---|---|---|
| [Producer](symposium/agents/producer/) | Qwen3.8 27B | Supervisor: writes the brief, decides which agent to call next, accepts the script |
| [Researcher](symposium/agents/researcher/) | Qwen3.8 27B | Four perspectives, question-and-answer research over Wikipedia and arXiv, outline |
| [Host](symposium/agents/host/) | Qwen3.8 27B | Asks the listener's questions and links the segments; states no facts |
| [Expert](symposium/agents/expert/) | Qwen3.8 27B | Answers only from the sourced notes |
| [Writer](symposium/agents/writer/) | Qwen3.8 27B | Turns the dialogue into natural, unscripted-sounding speech with citations; applies revisions |
| [Fact-Checker](symposium/agents/factchecker/) | Gemma4 31B | Checks every claim against the notes and sends unsupported lines back |
| [Voice](symposium/agents/voice/) | Dia2 or Kokoro | Voices the conversation, levels loudness to -16 LUFS, exports MP3 and timings |

Each agent lives in its own folder under `symposium/agents/` with its code, prompts
and a README (role, model, inputs, outputs, tools). Any agent can be run again on its
own against an earlier run: `symposium agent writer runs/<folder>`.

The research step follows STORM, the dialogue step follows PodAgent, and evaluation
follows PodEval. Language models run on the University of Oulu Lehmus AI server; speech
is generated locally with Dia2 (two-speaker dialogue model) when installed, or Kokoro-82M.

## Project layout

```text
symposium/
  agents/<name>/   one folder per agent: agent.py, prompts.py, README.md
  tools/           web search, note search, TTS engines, audio, show notes
  llm.py           the only place that calls the language models
  pipeline.py      step runner, full episode, single-agent reruns
  schemas.py       the contracts between agents (see docs/CONTRACTS.md)
  cli.py           the `symposium` command
configs/           models and settings
scripts/           Lehmus check, voice test, Dia2 renderer
tests/             offline tests (no network, no GPU)
docs/              plan, architecture, contracts, decision log
runs/              one folder per episode (not in git)
```

## Requirements

- Python 3.11 or 3.12 (Kokoro does not support 3.13 yet)
- `espeak-ng` and `ffmpeg`
  - Windows: `winget install espeak-ng.espeak-ng` and `winget install Gyan.FFmpeg`
  - macOS: `brew install espeak-ng ffmpeg`
  - Debian/Ubuntu: `sudo apt install espeak-ng ffmpeg`
- Access to Lehmus AI (university VPN and an API key)

## Setup

```bash
git clone https://github.com/Leili-M/symposium.git
cd symposium
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
make setup                       # or: pip install -e ".[dev]"
cp .env.example .env             # then put your Lehmus key and base URL in .env
```

### Optional: natural dialogue voices with Dia2

Kokoro reads each line on its own, which sounds like turns being read out. For a real
conversation feel, install [Dia2](https://github.com/nari-labs/dia2) (Apache 2.0, needs an
NVIDIA GPU; the 1B model fits in 4 GB) in a folder of its own, then point Symposium to it:

```bash
git clone https://github.com/nari-labs/dia2 ../dia2
cd ../dia2 && uv sync --python 3.13 && cd -
echo "SYMPOSIUM_DIA2_DIR=../dia2" >> .env    # use the full path on Windows
```

With `voices.engine: auto` (the default) the Voice agent uses Dia2 when it finds it and
Kokoro otherwise. Dia2 renders about a minute of conversation at a time, with short
Kokoro voice prompts so the host and expert keep their voices. An 8-minute episode takes
roughly 10 to 25 minutes on a laptop GPU.

## Check the setup

```bash
make check                                  # tests
python scripts/check_lehmus.py --list       # model ids on the server (VPN on)
python scripts/check_lehmus.py              # pass/fail table for every model and endpoint
python scripts/voice_test.py                # writes samples/voices.wav and prints the speed
```

## Usage

```bash
symposium make "Black holes"                # full episode: MP3, script and show notes (VPN on)
symposium make "Black holes" --fake-llm     # offline run with canned answers and beeps
symposium review "Black holes"              # the same without audio, prints support per round
symposium agent writer runs/<run folder>    # run one agent again on a copy of a run
symposium status runs/<run folder>          # every step of a run
symposium site runs/<run folder>            # website with the animated player in site/
```

## Web player

`symposium site runs/<run folder> ...` builds a static website in `site/` from the runs named (`--all` takes every finished run): an animated player where two
cartoon hosts talk in time with the audio (mouths follow the sound, driven by
`audio/timings.json`), the script scrolls along with a source link on every factual
line, and the fact-check result and show notes sit beside it. Preview it with
`python -m http.server -d site` and open http://localhost:8000. The same folder can be
published as is on GitHub Pages.

## Licence

MIT. See [LICENSE](LICENSE).
