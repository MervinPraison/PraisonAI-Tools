"""Example: Probe video metadata.

Needs FFmpeg. Run: python example_probe.py input.mp4
"""
import sys

from praisonai_tools.video import probe_video

result = probe_video(sys.argv[1] if len(sys.argv) > 1 else "input.mp4")

print(f"Duration: {result.duration}s")
print(f"Resolution: {result.width}x{result.height}")
print(f"FPS: {result.fps}")
print(f"Codec: {result.codec}")
