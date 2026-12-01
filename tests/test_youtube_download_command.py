"""Regression tests for the YouTube download command.

YouTube stopped serving progressive MP4 above 360p (and, increasingly, at all),
so the old "best[ext=mp4]" selector failed with "Requested format is not
available" even on a current yt-dlp. The download must ask for separate video
and audio streams. The impersonation-target resolver also used to pick junk
(the table header, or a target whose dependency is missing) and make yt-dlp
abort."""

import subprocess

import pytest

import backend.services.youtube_service as ys

OLD_RUNTIME_OUTPUT = """WARNING: Your yt-dlp version (2026.03.03) is older than 90 days!
         It is strongly recommended to always use the latest version.
         You installed yt-dlp with pip or using the wheel from PyPi; Use that to update.
         To suppress this warning, add --no-update to your command/config.
[info] Available impersonate targets
Client    OS   Source
--------------------------------------------
Tor       -    curl_cffi>=0.11 (unavailable)
"""

CURRENT_RUNTIME_OUTPUT = """[info] Available impersonate targets
Client          OS           Source
--------------------------------------
Chrome-133      Macos-15     curl_cffi
Chrome-136      Macos-15     curl_cffi
Safari-17.2     Ios-17.2     curl_cffi
Firefox         -            curl_cffi (unavailable)
"""


def test_format_selector_asks_for_separate_streams_not_progressive_mp4():
    selector = ys._video_format_selector(1080)

    assert selector.startswith("bv*[height<=1080]")
    assert "+ba" in selector
    # The final alternative must still accept a single combined stream.
    assert selector.endswith("/b")
    assert "best[ext=mp4]" not in selector


def test_loose_fallback_format_is_not_progressive_only():
    assert ys._LOOSE_VIDEO_FORMAT == "bv*+ba/b"


def test_available_clients_ignore_warnings_header_and_unavailable_rows():
    assert ys._available_impersonate_clients(OLD_RUNTIME_OUTPUT) == []
    assert ys._available_impersonate_clients(CURRENT_RUNTIME_OUTPUT) == [
        "Chrome-133",
        "Chrome-136",
        "Safari-17.2",
    ]


def _resolve_with_output(monkeypatch, output):
    monkeypatch.setattr(ys, "_IMPERSONATE_TARGET_CACHE", None)
    monkeypatch.setattr(ys, "_IMPERSONATE_TARGET_CHECKED", False)
    monkeypatch.delenv("YTDLP_IMPERSONATE_TARGET", raising=False)
    monkeypatch.setattr(
        ys.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=output, stderr=""),
    )
    return ys._resolve_impersonate_target()


def test_impersonation_is_skipped_when_no_target_is_really_available(monkeypatch):
    assert _resolve_with_output(monkeypatch, OLD_RUNTIME_OUTPUT) is None


def test_impersonation_uses_the_preferred_client_when_available(monkeypatch):
    assert _resolve_with_output(monkeypatch, CURRENT_RUNTIME_OUTPUT) == "chrome"


def test_impersonation_falls_back_to_another_available_client(monkeypatch):
    monkeypatch.setenv("YTDLP_IMPERSONATE_TARGET", "chrome")
    only_safari = CURRENT_RUNTIME_OUTPUT.replace("Chrome-133", "Edge-101").replace(
        "Chrome-136", "Safari-18.0"
    )
    monkeypatch.setattr(ys, "_IMPERSONATE_TARGET_CACHE", None)
    monkeypatch.setattr(ys, "_IMPERSONATE_TARGET_CHECKED", False)
    monkeypatch.setattr(
        ys.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=only_safari, stderr=""),
    )

    assert ys._resolve_impersonate_target() == "Edge-101"


@pytest.mark.parametrize("audio_only,expected_prefix", [(False, "bv*[height<="), (True, "bestaudio")])
def test_download_video_passes_the_new_selector_to_yt_dlp(monkeypatch, tmp_path, audio_only, expected_prefix):
    out_dir = tmp_path / "job1"
    video = out_dir / "clip.mp4"
    seen = {}

    def fake_run(cmd, *args, **kwargs):
        seen["cmd"] = list(cmd)
        out_dir.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"x")
        return subprocess.CompletedProcess(cmd, 0, stdout=f"{video}\n", stderr="")

    monkeypatch.setattr(ys.settings, "video_dir", str(tmp_path))
    monkeypatch.setattr(ys, "_get_cookies_file", lambda: (None, False))
    monkeypatch.setattr(ys, "_resolve_impersonate_target", lambda: None)
    monkeypatch.setattr(ys.subprocess, "run", fake_run)

    path, _title = ys.download_video("https://www.youtube.com/watch?v=abc", "job1", audio_only=audio_only)

    fmt = seen["cmd"][seen["cmd"].index("--format") + 1]
    assert fmt.startswith(expected_prefix)
    assert "best[ext=mp4]" not in fmt
    assert path == video
