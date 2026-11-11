import json
import sys
import tempfile
import threading
import unittest
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engines.creator import adobe, drafts, fcpxml, highlights, media, thumbnails, youtube
from engines.creator.highlights import Segment


class MediaTests(unittest.TestCase):
    def test_cut_cmd_is_argv_with_no_shell_metachar_interpretation(self):
        cmd = media.cut_cmd("ffmpeg", "a b; rm -rf.mp4", 1, 5.5, "out.mp4")
        self.assertIsInstance(cmd, list)
        self.assertIn("a b; rm -rf.mp4", cmd)
        self.assertEqual(cmd[cmd.index("-ss") + 1], "1.000")

    def test_option_injection_and_bad_times_rejected(self):
        with self.assertRaises(media.MediaError):
            media.cut_cmd("ffmpeg", "-i evil", 0, 1, "o.mp4")
        with self.assertRaises(media.MediaError):
            media.cut_cmd("ffmpeg", "a.mp4", 5, 5, "o.mp4")
        with self.assertRaises(media.MediaError):
            media.frame_cmd("ffmpeg", "a.mp4", -1, "o.png")

    def test_concat_list_escapes_quotes(self):
        text = media.concat_list_text(["C:\\v\\it's.mp4"])
        self.assertIn(r"'\''", text)

    def test_parse_silences(self):
        err = "silence_start: 1.5\nsilence_end: 3.25 | silence_duration: 1.75\nsilence_start: 9\n"
        self.assertEqual(media.parse_silences(err), [(1.5, 3.25)])

    def test_missing_ffmpeg_reported_honestly(self):
        from tools import creator_tools
        with patch.object(media, "find_ffmpeg", return_value=None):
            self.assertIn("ffmpeg kurulu değil", creator_tools.video_cut({"src": "a", "out": "b", "start": 0, "end": 1}))


class VerticalCmdTests(unittest.TestCase):
    def test_filter_covers_target_then_crops_and_sets_sar(self):
        cmd = media.vertical_cmd("ffmpeg", "a.mp4", "o.mp4")
        vf = cmd[cmd.index("-vf") + 1]
        self.assertIn("force_original_aspect_ratio=increase", vf)
        self.assertIn("crop=1080:1920", vf)
        self.assertTrue(vf.endswith("setsar=1"))
        self.assertNotIn("ih*9/16", vf)
        self.assertIn("yuv420p", cmd)


def _probe(ffprobe, path):
    import subprocess
    out = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,"
         "sample_aspect_ratio,duration", "-of", "json", str(path)],
        capture_output=True, text=True, timeout=60).stdout
    return json.loads(out)["streams"]


class VerticalRealFfmpegTests(unittest.TestCase):
    """Gerçek ffmpeg + sentetik medya (geçici klasör). ffmpeg yoksa ATLANIR (doğrulanmadı sayılır)."""

    @classmethod
    def setUpClass(cls):
        import shutil
        ffmpeg = media.find_ffmpeg() or shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            raise unittest.SkipTest("ffmpeg/ffprobe yok: gerçek render NOT VERIFIED")
        cls.ffmpeg, cls.ffprobe = str(ffmpeg), str(ffprobe)

    def _make_src(self, tmp, w, h):
        import subprocess
        src = Path(tmp) / f"src_{w}x{h}.mp4"
        r = subprocess.run(
            [self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
             "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate=25:duration=2",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)],
            capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        return src

    def test_three_source_shapes_become_1080x1920_sar1_in_sync(self):
        import subprocess
        for w, h in ((1280, 720), (720, 1280), (720, 1600)):
            with self.subTest(src=f"{w}x{h}"), tempfile.TemporaryDirectory() as tmp:
                src = self._make_src(tmp, w, h)
                out = Path(tmp) / "out.mp4"
                r = subprocess.run(media.vertical_cmd(self.ffmpeg, src, out),
                                   capture_output=True, text=True, timeout=180)
                self.assertEqual(r.returncode, 0, r.stderr[-400:])
                streams = _probe(self.ffprobe, out)
                v = next(s for s in streams if s["codec_type"] == "video")
                a = next(s for s in streams if s["codec_type"] == "audio")
                self.assertEqual((v["width"], v["height"]), (1080, 1920))
                self.assertIn(v["sample_aspect_ratio"], ("1:1", "N/A"))
                self.assertEqual(v["codec_name"], "h264")
                self.assertEqual(a["codec_name"], "aac")
                self.assertLess(abs(float(v["duration"]) - float(a["duration"])), 0.12)


class HighlightTests(unittest.TestCase):
    def segs(self):
        return [Segment(i * 5, i * 5 + 5, t, e) for i, (t, e) in enumerate([
            ("sakin giriş", 0.1), ("bu inanılmaz! gördün mü?", 0.9), ("harika bir an!", 0.8),
            ("devam ediyoruz", 0.2), ("sıradan konuşma", 0.1), ("bitiriş", 0.1), ("final oyun şampiyonluk!!", 0.95),
            ("kapanış", 0.1)])]

    def test_picks_best_non_overlapping_within_length_bounds(self):
        picks = highlights.pick_highlights(self.segs(), 2, min_len=10, max_len=30, keywords=["şampiyonluk"])
        self.assertEqual(len(picks), 2)
        for h in picks:
            self.assertGreaterEqual(h.end - h.start, 10)
            self.assertLessEqual(h.end - h.start, 30)
        self.assertLessEqual(picks[0].end, picks[1].start)
        self.assertTrue(any("şampiyonluk" in h.text for h in picks))

    def test_turkish_keyword_fold(self):
        seg = Segment(0, 5, "ILIK hava")
        self.assertGreater(highlights.score_segment(seg, ["ılık"]), highlights.score_segment(seg, ["soğuk"]))

    def test_srt_roundtrip(self):
        segs = [Segment(0, 1.5, "Merhaba"), Segment(3723.25, 3725, "İkinci satır")]
        parsed = highlights.parse_srt(highlights.to_srt(segs))
        self.assertEqual([(s.start, s.end, s.text) for s in parsed], [(0, 1.5, "Merhaba"), (3723.25, 3725, "İkinci satır")])
        self.assertEqual(highlights.srt_time(3723.25), "01:02:03,250")

    def test_empty_input(self):
        self.assertEqual(highlights.pick_highlights([], 3), [])


class ThumbnailAndExportTests(unittest.TestCase):
    def test_thumbnail_size_and_blank_title(self):
        with tempfile.TemporaryDirectory() as d:
            out = thumbnails.make_thumbnail("Bu videoyu kaçırma çok uzun bir başlık deneme", Path(d) / "t.png")
            from PIL import Image
            with Image.open(out) as img:
                self.assertEqual(img.size, (1280, 720))
            with self.assertRaises(ValueError):
                thumbnails.make_thumbnail("  ", Path(d) / "x.png")

    def test_fcpxml_wellformed_and_frame_math(self):
        xml = fcpxml.build_fcpxml("T", [("C:/v/a.mp4", 1.0, 3.0), ("C:/v/b.mp4", 0.0, 2.5)], fps=30)
        root = ET.fromstring(xml.split("\n", 2)[2])
        items = root.findall(".//clipitem")
        self.assertEqual([i.find("start").text for i in items], ["0", "60"])
        self.assertEqual([i.find("end").text for i in items], ["60", "135"])
        self.assertEqual(root.find("sequence/duration").text, "135")
        with self.assertRaises(ValueError):
            fcpxml.build_fcpxml("T", [("a", 3, 1)])

    def test_aerender_cmd_validates(self):
        self.assertEqual(adobe.aerender_cmd("ae.exe", "p.aep", "Main", "o.mov", frames=(0, 10))[-4:], ["-s", "0", "-e", "10"])
        with self.assertRaises(ValueError):
            adobe.aerender_cmd("ae.exe", "-evil", "Main", "o.mov")
        self.assertIn("beginUndoGroup", adobe.jsx_import_and_cut([("C:\\a.mp4", 0, 2)]))


class DraftGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.video = Path(self.tmp.name) / "v.mp4"
        self.video.write_bytes(b"video-bytes")
        self.store = drafts.DraftStore(Path(self.tmp.name) / "d.json")

    def ready(self):
        d = self.store.create("Başlık", video=str(self.video), tags=["a"])
        return self.store.prepare(d["id"])

    def test_defaults_private_and_unpublished(self):
        d = self.store.create("x")
        self.assertEqual((d["privacy"], d["status"]), ("private", "draft"))
        with self.assertRaises(drafts.DraftError):
            self.store.verify_for_publish(d["id"], "")  # not prepared

    def test_hash_binds_video_and_metadata(self):
        d = self.ready()
        self.store.verify_for_publish(d["id"], d["content_hash"])
        with self.assertRaises(drafts.DraftError):
            self.store.verify_for_publish(d["id"], "0" * 64)
        self.video.write_bytes(b"tampered")  # file changed after approval
        with self.assertRaises(drafts.DraftError):
            self.store.verify_for_publish(d["id"], d["content_hash"])

    def test_edit_invalidates_approval(self):
        d = self.ready()
        self.store.update_metadata(d["id"], title="Başka")
        with self.assertRaises(drafts.DraftError):
            self.store.verify_for_publish(d["id"], d["content_hash"])

    def test_invalid_inputs(self):
        for kwargs in ({"title": " "}, {"title": "x", "platform": "myspace"}, {"title": "x", "privacy": "world"}):
            with self.assertRaises(drafts.DraftError):
                self.store.create(**kwargs)

    def test_published_cannot_be_prepared_again(self):
        d = self.ready()
        self.store.mark_published(d["id"], "abc")
        with self.assertRaises(drafts.DraftError):
            self.store.prepare(d["id"])


class YouTubeMockTests(unittest.TestCase):
    def test_pkce_and_auth_url(self):
        verifier, challenge = youtube.generate_pkce()
        import base64, hashlib
        self.assertEqual(challenge, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode())
        url = youtube.build_auth_url("cid", "http://127.0.0.1:1/", challenge, "st")
        for part in ("code_challenge_method=S256", "state=st", "access_type=offline"):
            self.assertIn(part, url)

    def test_loopback_state_mismatch_rejected_and_match_accepted(self):
        for state, ok in (("good", True), ("evil", False)):
            server = youtube.LoopbackServer()
            self.assertTrue(server.redirect_uri.startswith("http://127.0.0.1:"))
            threading.Thread(target=lambda s=state, sv=server: urllib.request.urlopen(
                f"{sv.redirect_uri}?code=CODE&state={s}", timeout=5).read(), daemon=True).start()
            if ok:
                self.assertEqual(server.wait("good", timeout=5), "CODE")
            else:
                with self.assertRaises(youtube.YouTubeError):
                    server.wait("good", timeout=5)

    def test_upload_flow_with_mock_http_defaults_private(self):
        calls = []

        def fake(method, url, **kw):
            calls.append((method, url, kw))
            if method == "POST":
                return {"status": 200, "headers": {"Location": "https://up/session"}, "json": None}
            return {"status": 200, "headers": {}, "json": {"id": "VID123"}}

        with tempfile.TemporaryDirectory() as d:
            video = Path(d) / "v.mp4"
            video.write_bytes(b"x")
            vid = youtube.YouTubeClient(lambda: "tok", fake).upload(video, title="t", description="", tags=[])
        self.assertEqual(vid, "VID123")
        self.assertEqual(calls[0][2]["json"]["status"]["privacyStatus"], "private")
        self.assertEqual(calls[0][2]["headers"]["Authorization"], "Bearer tok")

    def test_upload_failure_and_bad_privacy(self):
        client = youtube.YouTubeClient(lambda: "t", lambda *a, **k: {"status": 403, "headers": {}, "json": None})
        with tempfile.TemporaryDirectory() as d:
            v = Path(d) / "v"
            v.write_bytes(b"x")
            with self.assertRaises(youtube.YouTubeError):
                client.upload(v, title="t", description="", tags=[])
            with self.assertRaises(youtube.YouTubeError):
                client.upload(v, title="t", description="", tags=[], privacy="everyone")

    def test_token_exchange_error(self):
        with self.assertRaises(youtube.YouTubeError):
            youtube.exchange_code("c", "", "code", "v", "http://x", lambda *a, **k: {"status": 400, "json": None})


class PublishToolTests(unittest.TestCase):
    def setUp(self):
        from tools import creator_tools as T
        self.T = T
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.video = Path(self.tmp.name) / "v.mp4"
        self.video.write_bytes(b"data")
        self.store = drafts.DraftStore(Path(self.tmp.name) / "d.json")
        p = patch.object(T, "_store", lambda: self.store)
        p.start()
        self.addCleanup(p.stop)
        d = self.store.create("Final Videosu", video=str(self.video))
        self.draft = self.store.prepare(d["id"])
        self.args = {"draft_id": d["id"], "content_hash": self.draft["content_hash"],
                     "confirm_title": "Final Videosu", "privacy": "private"}

    def test_publish_is_critical_and_policy_always_confirms(self):
        from core.policy import PolicyEngine
        from core.tool_registry import ToolRegistry
        from core.dynamic_tools import register_all
        spec = {t.name: t for t in self.T.TOOLS}["youtube_publish"]
        self.assertEqual(spec.risk, "critical")
        registry = ToolRegistry()
        register_all(registry, self.T.TOOLS)
        self.assertEqual(PolicyEngine().evaluate(registry.get("youtube_publish"), self.args).action, "confirm")

    def test_publish_happy_path_uses_mock_client(self):
        class FakeClient:
            def __init__(self, token): pass
            def upload(self, video, **kw):
                self.kw = kw
                return "VID9"
        with patch.object(self.T.youtube, "YouTubeClient", FakeClient):
            out = self.T.youtube_publish(dict(self.args))
        self.assertIn("youtu.be/VID9", out)
        self.assertEqual(self.store.get(self.draft["id"])["status"], "published")

    def test_publish_refuses_title_privacy_hash_mismatch_and_replay(self):
        class Boom:
            def __init__(self, token): pass
            def upload(self, *a, **k): raise AssertionError("must not upload")
        with patch.object(self.T.youtube, "YouTubeClient", Boom):
            for bad in ({"confirm_title": "Başka"}, {"privacy": "public"}, {"content_hash": "0" * 64}):
                self.assertTrue(self.T.youtube_publish({**self.args, **bad}).startswith("Hata"), bad)
        self.store.mark_published(self.draft["id"], "done")
        self.assertTrue(self.T.youtube_publish(dict(self.args)).startswith("Hata"))  # replay refused

    def test_not_connected_gives_clear_error(self):
        with patch("core.secure_storage.load_secret", return_value=""), \
             patch("app_config.get_app_config_value", return_value=""):
            self.assertIn("bağlı değil", self.T.youtube_publish(dict(self.args)))

    def test_risk_classes(self):
        spec = {t.name: t for t in self.T.TOOLS}
        self.assertEqual(spec["youtube_connect"].risk, "high")
        self.assertEqual(spec["draft_create"].risk, "write")
        self.assertTrue(spec["youtube_analytics"].taints)


if __name__ == "__main__":
    unittest.main()
