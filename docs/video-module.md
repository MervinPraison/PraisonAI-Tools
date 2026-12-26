# Video Module

## Installation

```bash
pip install praisonai-tools
```

## Code Usage

```python
from praisonai_tools.video import (
    probe_video,
    transcribe_video,
    create_edit_plan,
    render_video,
    edit_video,
)

# Probe video metadata
result = probe_video("input.mp4")
print(f"Duration: {result.duration}s")
print(f"Resolution: {result.width}x{result.height}")

# Transcribe audio
transcript = transcribe_video("input.mp4")
print(transcript.text)
print(transcript.to_srt())

# Create edit plan
plan = create_edit_plan(
    transcript=transcript,
    duration=result.duration,
    remove_fillers=True,
    remove_repetitions=True,
    remove_silence=True,
)

# Render video
render_video(
    input_path="input.mp4",
    output_path="output.mp4",
    plan=plan,
)

# Full pipeline
result = edit_video(
    input_path="input.mp4",
    output_path="edited.mp4",
    preset="podcast",
    remove_fillers=True,
    remove_repetitions=True,
    remove_silence=True,
    verbose=True,
)
```

## Transcription models

Cuts and subtitles need word timestamps. On the OpenAI API only `whisper-1` has them, and OpenAI stops it on
February 26, 2027. Its replacement, `gpt-transcribe`, returns text only. With no `model` given:

| You need | Used |
|----------|------|
| Text only (`timestamps=False`, `transcribe --format txt`) | `gpt-transcribe` |
| Timestamps, `srt`, `plan`, `edit` | `whisper-1`; once OpenAI has stopped it, faster-whisper if installed, otherwise an error |
| `use_local=True`, `--local` | faster-whisper, model `base` |
| `OPENAI_BASE_URL` set to another server | `whisper-1` on that server |

To keep timestamps after that date, run `pip install faster-whisper`, or set `OPENAI_BASE_URL` to an
OpenAI-compatible server that serves Whisper.

```python
text = transcribe_video("input.mp4", timestamps=False).text
transcript = transcribe_video("input.mp4", use_local=True, model="large-v3")
```

## Classes

### VideoProbeResult

```python
@dataclass
class VideoProbeResult:
    path: str
    duration: float
    width: int
    height: int
    fps: float
    codec: str
    audio_codec: Optional[str]
    audio_sample_rate: Optional[int]
    audio_channels: Optional[int]
    size_bytes: int
    format_name: str
    bit_rate: int
    streams: List[Dict[str, Any]]
```

### TranscriptResult

```python
@dataclass
class TranscriptResult:
    text: str
    words: List[Word]
    language: str
    duration: float
    
    def to_srt(self) -> str: ...
    def to_dict(self) -> dict: ...
```

### EditPlan

```python
@dataclass
class EditPlan:
    segments: List[Segment]
    original_duration: float
    edited_duration: float
    removed_duration: float
    removal_summary: Dict[str, float]
```

### VideoEditResult

```python
@dataclass
class VideoEditResult:
    input_path: str
    output_path: str
    probe: VideoProbeResult
    transcript: TranscriptResult
    plan: EditPlan
    success: bool
    error: Optional[str]
    artifacts: Dict[str, str]
```

## Presets

| Preset | Fillers | Repetitions | Silence | Tangents |
|--------|---------|-------------|---------|----------|
| podcast | ✓ | ✓ | ✓ | ✗ |
| meeting | ✓ | ✗ | ✓ | ✗ |
| course | ✓ | ✓ | ✓ | ✓ |
| clean | ✓ | ✓ | ✓ | ✓ |

In `edit_video` the preset (default `podcast`) decides these four settings: `remove_fillers`, `remove_repetitions`,
`remove_silence` and `remove_tangents` do not change it. To choose them yourself, use `create_edit_plan` and
`render_video`. Tangents are not detected yet, so that setting removes nothing.
