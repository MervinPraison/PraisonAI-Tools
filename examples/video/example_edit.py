"""Example: Full video editing pipeline.

Needs FFmpeg and OPENAI_API_KEY. Run: python example_edit.py input.mp4
"""
import sys

from praisonai_tools.video import edit_video

result = edit_video(
    input_path=sys.argv[1] if len(sys.argv) > 1 else "input.mp4",
    output_path="edited_example.mp4",
    preset="podcast",
    verbose=True,
)

if result.success:
    print(f"Success! Output: {result.output_path}")
    print(f"Artifacts: {result.artifacts}")
else:
    print(f"Failed: {result.error}")
