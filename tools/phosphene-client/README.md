# Phosphene image and video clients

For coordinated production, use the [Control Center](../../web/README.md) Studio queue for typed image, video and registered animation requests. Phosphene itself remains managed by Pinokio. Direct client invocations do not automatically enter the studio queue; pause/drain it and verify provider idle state before standalone generation.

Standalone Python 3 client for the loopback Phosphene API. It supports LTX text-to-video/image-to-video and live-advertised Hailuo H3 start/end keyframes. It submits one asynchronous job, polls `/status`, requests `/stop?id=…` on timeout or interruption, waits until the server confirms a terminal state, downloads the MP4 via `/file`, validates the video stream with `ffprobe`, and writes a JSON sidecar under `~/AIStudio/outputs/video`.

Every real generation must run under the shared scheduler:

```sh
python3 ~/AIStudio/tools/gpu-job-scheduler/gpu_job_scheduler.py --wait-timeout 3600 -- \
  python3 ~/AIStudio/tools/phosphene-client/phosphene_client.py \
  --mode t2v --prompt "A slow aerial establishing shot over a fogbound fjord" \
  --duration 5 --width 512 --height 320 --quality balanced --output-name fjord-establishing
```

The default API is `http://127.0.0.1:8198`; override with `PHOSPHENE_URL`. LTX frame count is rounded to `8n+1` at 24 fps. H3 keyframes require both `--start-image` and `--end-image`, `--engine h3 --mode keyframe`, plus `--h3-quality` and `--h3-length`. The client derives and checks dimensions/frame count against the current live H3 preset and refuses if H3 keyframes or that preset are unavailable; LTX tier flags do not override H3 capabilities. LTX options: `--mode t2v|i2v`, `--prompt`, `--duration` or `--frames`, `--width`, `--height`, `--quality`, `--seed`, `--image`. H3 options: `--engine h3 --mode keyframe --start-image PATH --end-image PATH --h3-quality draft --h3-length 3s`. Both support `--output-name`, `--job-timeout`, `--poll-interval`, `--dry-run`. Existing MP4/JSON files are never overwritten. Output names gain a timestamp. `--dry-run` does not invoke the server or scheduler.

On cancellation uncertainty, the client stays alive and retains the scheduler lock until Phosphene reports the job terminal (or no longer running/queued). Do not kill the client or scheduler to recover a stuck job; inspect Phosphene status and use its stop controls. The API's hard `/stop?id=…` endpoint is documented by Phosphene and is issued on timeout/interruption. The scheduler's guardian covers the child process group if its parent exits, but cannot guarantee protection from host power loss or out-of-process jobs that Phosphene itself starts. A lost client before obtaining a job ID is inherently ambiguous; check `/status` and the panel before launching another render.

## Validation and tests

```sh
python3 -m unittest discover -s ~/AIStudio/tools/phosphene-client/tests -v
```

Tests use mocked API and ffprobe responses; no model is loaded and no GPU generation occurs.


## FLUX 3 image generation

Install the image-client dependency in its environment:
```sh
.venv/bin/python -m pip install -r requirements.txt
```

Start Phosphene in Pinokio, install a compatible FLUX 3 preset and review its
license. From AIStudio:
```sh
PY=tools/phosphene-client/.venv/bin/python
mkdir -p outputs/images/concepts/example/r001
printf '%s\n' 'Original game environment concept, readable shapes' > outputs/images/concepts/example/r001/prompt.txt
"$PY" tools/gpu-job-scheduler/gpu_job_scheduler.py --wait-timeout 3600 -- \
  "$PY" tools/phosphene-client/phosphene_image_client.py \
  --prompt-file outputs/images/concepts/example/r001/prompt.txt \
  --output outputs/images/concepts/example/r001/candidate.png \
  --preset flux3_distilled_q4 --aspect 16:9s --seed 41
```

Add `--reference /absolute/path/to/reference.png` for reference-conditioned
generation. Supported small presets are `1:1s`, `9:16s`, and `16:9s`.
Use `--dry-run` to inspect the request and hardware/cache capabilities without
generation. Each job needs a unique output folder; the client preserves its
job receipt and provider metadata and refuses to overwrite an existing
candidate. An ambiguous submission must be inspected before retrying.
All model downloads and license acceptance are managed by Phosphene.
