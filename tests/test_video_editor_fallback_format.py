"""The MoviePy fallback used when the ffmpeg fast path fails.

It used to leave a landscape source at 1080x607 (the comment promised ffmpeg
would pad it later, but nothing did) and write yuv444p, which most players and
social-media uploaders reject. Whatever path renders a clip, the result must be
a playable 1080x1920 yuv420p short."""

import json
import shutil
import subprocess

import pytest

import backend.video.video_editor as video_editor

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


@pytest.mark.parametrize("size", [(1280, 720), (720, 1280), (1080, 1920), (640, 640)])
def test_crop_to_portrait_always_yields_1080x1920(size):
    from moviepy import ColorClip

    source = ColorClip(size=size, color=(10, 120, 200)).with_duration(1)

    result = video_editor._crop_to_portrait(source)

    assert tuple(result.size) == (1080, 1920)
    assert result.duration == pytest.approx(1)


def _probe(path):
    out = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,pix_fmt,codec_name",
            "-of", "json", str(path),
        ],
        capture_output=True, text=True, check=True,
    ).stdout
    return json.loads(out)["streams"][0]


def test_moviepy_fallback_renders_a_playable_portrait_clip(tmp_path, monkeypatch):
    source = tmp_path / "landscape.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i", "color=c=0x224466:s=1280x720:r=30:d=2",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(source),
        ],
        check=True,
    )
    monkeypatch.setattr(video_editor.settings, "clips_dir", str(tmp_path / "clips"))
    # Simulate the ffmpeg fast path failing (e.g. a build without libass).
    monkeypatch.setattr(video_editor, "_render_with_ffmpeg", lambda *a, **k: False)

    result = video_editor.render_clip(
        str(source), {"start": 0.0, "end": 1.5, "title": "t", "hook": "h"}, "job-fallback", 0
    )

    rendered = tmp_path / "clips" / "job-fallback" / "clip_01.mp4"
    assert result["file"].endswith("clip_01.mp4")
    stream = _probe(rendered)
    assert (stream["width"], stream["height"]) == (1080, 1920)
    assert stream["pix_fmt"] == "yuv420p"
    assert stream["codec_name"] == "h264"
