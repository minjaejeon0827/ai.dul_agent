"""크롤러: 허용 호스트·robots.txt 준수, BS4 파싱, 중복·안내문 제거, 민감 표현 표시, 원문 대조."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from crawler.fetchers import FetchBlocked, FetchPolicy, HttpxFetcher
from crawler.pipeline import CandidatePipeline, text_hash
from crawler.verify_sources import match_score

FIX = Path(__file__).resolve().parent / "fixtures" / "crawler"
SOURCE = {"id": "wikisource_yun_dongju", "name": "fixture", "url": "https://ko.wikisource.org/wiki/x", "language": "ko",
          "author": "윤동주", "work": "하늘과 바람과 별과 시", "selector": "div.mw-parser-output div.poem p, div.mw-parser-output p"}


def fetcher(handler) -> HttpxFetcher:
    """MockTransport 수집기."""
    policy = FetchPolicy("AidulTest/1.0", {"ko.wikisource.org"}, interval_seconds=0)
    return HttpxFetcher(policy, transport=httpx.MockTransport(handler))


def test_pipeline_dedupes_and_drops_boilerplate():
    cands = CandidatePipeline().build((FIX / "wikisource_yun_dongju.html").read_text(encoding="utf-8"), SOURCE)
    statuses = [c.status for c in cands]
    assert statuses.count("duplicate") == 2
    assert all("저작권" not in c.raw_text for c in cands if c.status == "collected")
    flagged = [c for c in cands if c.review_flags]
    assert flagged and "죽음·자해" in flagged[0].review_flags  # 자동 제외가 아니라 사람 검토 표시


def test_hash_normalizes_spacing_and_punctuation():
    assert text_hash("천 리 길도, 한 걸음부터!") == text_hash("천리길도 한걸음부터")


def test_disallowed_host_is_never_requested():
    calls = []
    f = fetcher(lambda r: calls.append(r) or httpx.Response(200, text="ok"))
    with pytest.raises(FetchBlocked):
        f.fetch("https://evil.example/page")
    with pytest.raises(FetchBlocked):
        f.fetch("file:///etc/passwd")
    assert calls == []


def test_robots_txt_disallow_is_respected():
    def handler(request: httpx.Request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private/\n")
        return httpx.Response(200, text="<p>본문</p>")

    f = fetcher(handler)
    with pytest.raises(FetchBlocked):
        f.fetch("https://ko.wikisource.org/private/a")
    assert "본문" in f.fetch("https://ko.wikisource.org/wiki/a")


def test_robots_unreachable_means_do_not_crawl():
    def handler(request):
        raise httpx.ConnectError("offline")

    with pytest.raises(FetchBlocked):
        fetcher(handler).fetch("https://ko.wikisource.org/wiki/a")


def test_source_verification_detects_missing_text():
    html = (FIX / "gutenberg_anne.html").read_text(encoding="utf-8")
    assert match_score("Marilla, isn't it nice to think that tomorrow is a new day with no mistakes in it yet?", html) == 100
    assert match_score("I'm so glad I live in a world where there are Octobers.", html) < 90
