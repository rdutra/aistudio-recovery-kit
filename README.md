# AIStudio recovery kit

Recovery kit for this Apple Silicon Mac's local AI tools. It keeps our custom clients, Codex skills, dmux hook documentation, and repeatable setup scripts in Git. It does not store virtual environments, model weights, generated media, Codex sessions, or credentials.

For the complete factory-reset recipe, follow [QUICKSTART.md](QUICKSTART.md).

## Restore the machine

1. Install macOS command line tools and Homebrew.
2. Clone this repository to `~/AIStudio`.
3. Run `./scripts/setup-macos.sh` to install Homebrew packages, dmux, Codex CLI, Pinokio, the Python clients, ACE-Step, and the four game skills.
4. Open Pinokio once and complete its first-run setup.
5. Run `./scripts/download-audio-models.sh` to pre-download the audio model repos. Run `./scripts/download-image-models.sh` only if you want the separate FLUX.2 image model; Phosphene manages its own image/video model downloads.
6. In Pinokio, open **Discover**, find **Phosphene**, and select **Install**. Start it from Pinokio after installation completes.
7. Run `codex` and sign in. Install ChatGPT desktop separately from [chatgpt.com/download](https://chatgpt.com/download) if you use its Codex app.

Core setup does not automatically download model weights. The audio and optional image download scripts place model files in Hugging Face's normal cache. Install Phosphene and its weights through Pinokio's UI. The Pinokio helper installs the latest Apple Silicon release into `~/Applications/Pinokio.app`; macOS first launch and permissions remain a user step.

## Included tools

- **dmux** 5.11.1 and tmux; `.dmux-hooks/` contains dmux hook documentation and examples. There are no active custom lifecycle hooks in this kit.
- **Codex CLI**, installed through npm; sign-in and app/plugin connections are completed in Codex after setup.
- **MFLUX** image client, pinned to 0.24.0.
- **Phosphene FLUX 3 Klein** local image generation through the Pinokio panel API. The game-art skill uses the Q4 preset on this 24 GB Mac; MFLUX remains available as a separate fallback.
- **ACE-Step 1.5** and our API client. The upstream source is cloned at the commit recorded in `versions.lock`.
- **MLX AudioGen** SFX client, plus its Python requirements.
- **Phosphene** video client; Pinokio manages the Phosphene engine, Python environment, and LTX model files.
- **Sprite processor and technical QA** under `tools/sprite-processor/` for deterministic, timestamp-aware video-to-sprite exports, read-only animation validation, and visual diagnostics. FFmpeg/FFprobe are installed by setup; Python dependencies use an isolated virtual environment.
- **Character animation generator** skill at `skills/generate-game-animation/` and orchestrator at `tools/game-animation/`. It prepares approved starting images, schedules Phosphene I2V using the shared GPU lock, and runs sprite processing/QC without publishing to a game repository.
- **Deterministic 2D cutout animation** under `tools/rig-animation/`: CPU-only layered artwork, skeletal keyframes, loop/foot-contact and exact endpoint checks, sprite atlases and review previews. Secondary for mechanical or explicitly modular motion. The Third Interface uses Phosphene H3 full-frame illustrated sprites as its primary character animation backend.
- **Semantic visual validator** skill at `skills/validate-game-assets/` and provider framework at `tools/vision-validator/`. It defaults to Terra through authenticated Codex CLI, compares references to still images or timestamped video samples, and records conservative structured results. It remains separate from deterministic technical QC.
- **Shared GPU scheduler** and generation skills for game art, music, SFX, cinematics, and character animation.

## Models

`scripts/download-audio-models.sh` downloads AudioGen Medium, T5 Large, ACE-Step 1.5, and the ACE-Step 5Hz LM. `scripts/download-image-models.sh` separately downloads FLUX.2 Klein 4B for the MFLUX image client. Both may need a Hugging Face login if a repo's access policy requires it. The AudioGen Medium model is non-commercial under its model license; the script does not grant new rights.

In Pinokio, open Discover, find Phosphene, and choose Install. Its base LTX-2.5 Q4 engine and support assets require substantial disk space (about 27.5 GB before first start, with about 10.7 GB of extras downloaded afterward). Q8, High, Hailuo H3, YuE2 music, and character-training assets are optional. Download them from Phosphene only if you need them. Check each model's included license terms before commercial use.

## Launching services

- ACE-Step API: `cd ~/AIStudio/tools/ACE-Step-1.5 && ./start_api_server_macos.sh`. The client expects port `8001`.
- Phosphene: use Pinokio's Start button; its client expects `http://127.0.0.1:8198`.
- MFLUX, AudioGen, and the custom clients launch on demand.

## Kept out of Git

`outputs/` holds generated media and is ignored. Model caches, Phosphene's Pinokio data, `.venv` directories, API keys, Codex login/session data, and personal Codex databases are also outside this repo. Back up outputs separately if you want to preserve them across a factory reset. Reconnect GitHub, Hugging Face, and any other accounts after reinstalling; do not put tokens in this repo.

## Optional local checks

```sh
tools/ace-step-client/.venv/bin/python -m unittest discover -s tools/ace-step-client/tests
tools/phosphene-client/.venv/bin/python -m unittest discover -s tools/phosphene-client/tests
tools/mlx-audiocraft/.venv/bin/python -m unittest discover -s tools/mlx-audiocraft/tests
tools/sprite-processor/.venv/bin/python -m unittest discover -s tools/sprite-processor/tests
tools/sprite-processor/.venv/bin/python -m unittest discover -s tools/rig-animation/tests
```

The scripts do not run these checks automatically.

