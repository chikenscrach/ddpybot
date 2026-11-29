import asyncio
from unittest.mock import AsyncMock, call

import pytest

from cmds.ptt import (
    PTT,
    ArticleNotFoundError,
    build_full_file,
    normalize_ptt_url,
    parse_moptt,
    parse_ptt,
    parse_pttweb,
    ptt_to_pttweb_url,
)

FIXTURE_HTML = '''<html><head><title>Re: [閒聊] 測試 - 看板 C_Chat - 批踢踢實業坊</title></head>
<body><div id="main-content">
<div class="article-metaline"><span class="article-meta-tag">作者</span><span class="article-meta-value">tester (測試員)</span></div>
<div class="article-metaline"><span class="article-meta-tag">標題</span><span class="article-meta-value">Re: [閒聊] 測試</span></div>
<div class="article-metaline-right"><span class="article-meta-tag">看板</span><span class="article-meta-value">C_Chat</span></div>
<div class="article-metaline"><span class="article-meta-tag">時間</span><span class="article-meta-value">Mon Jul 13 12:00:00 2026</span></div>
這是內文第一行
第二行
※ 發信站: 批踢踢實業坊(ptt.cc), 來自: 1.2.3.4
<div class="push"><span class="push-tag">推 </span><span class="push-userid">alice</span><span class="push-content">: 推推</span><span class="push-ipdatetime">07/13 12:01</span></div>
<div class="push"><span class="push-tag">噓 </span><span class="push-userid">bob</span><span class="push-content">: 噓</span><span class="push-ipdatetime">07/13 12:02</span></div>
<div class="push"><span class="push-tag">→ </span><span class="push-userid">carol</span><span class="push-content">: 路過</span><span class="push-ipdatetime">07/13 12:03</span></div>
</div></body></html>'''

URL = "https://www.ptt.cc/bbs/C_Chat/M.test.html"


# ── normalize_ptt_url ──

def test_normalize_full_https():
    assert normalize_ptt_url(URL) == URL


def test_normalize_upgrades_http():
    assert normalize_ptt_url(URL.replace("https://", "http://")) == URL


def test_normalize_adds_scheme():
    assert normalize_ptt_url("www.ptt.cc/bbs/C_Chat/M.test.html") == URL


def test_normalize_rejects_non_ptt():
    with pytest.raises(ValueError):
        normalize_ptt_url("https://example.com/bbs/whatever")


def test_normalize_rejects_non_article():
    with pytest.raises(ValueError):
        normalize_ptt_url("https://www.ptt.cc/index.html")


# ── parse_ptt ──

def test_parse_metadata():
    data = parse_ptt(FIXTURE_HTML, URL)
    assert data["author"] == "tester (測試員)"
    assert data["board"] == "C_Chat"
    assert data["title"] == "Re: [閒聊] 測試"


def test_parse_body_cut_before_signature():
    data = parse_ptt(FIXTURE_HTML, URL)
    assert data["body"] == "這是內文第一行\n第二行"
    assert "發信站" not in data["body"]


def test_parse_push_counts():
    data = parse_ptt(FIXTURE_HTML, URL)
    assert data["push_count"] == 1
    assert data["boo_count"] == 1
    assert data["arrow_count"] == 1
    assert data["total"] == 3
    assert data["pushes"][0]["userid"] == "alice"
    assert data["pushes"][0]["content"] == "推推"


def test_parse_404_page():
    # 404 需為 ArticleNotFoundError 才會觸發 pttweb 備份 fallback
    with pytest.raises(ArticleNotFoundError):
        parse_ptt("<html><head><title>404 - Not Found</title></head><body></body></html>", URL)


# ── ptt_to_pttweb_url ──

def test_pttweb_url_strips_html_suffix():
    assert (
        ptt_to_pttweb_url("https://www.ptt.cc/bbs/C_Chat/M.1782889510.A.9DF.html")
        == "https://www.pttweb.cc/bbs/C_Chat/M.1782889510.A.9DF"
    )


def test_pttweb_url_ignores_query_string():
    assert (
        ptt_to_pttweb_url("https://www.ptt.cc/bbs/Gossiping/M.123.A.456.html?from=share")
        == "https://www.pttweb.cc/bbs/Gossiping/M.123.A.456"
    )


def test_pttweb_url_rejects_non_article():
    with pytest.raises(ValueError):
        ptt_to_pttweb_url("https://www.ptt.cc/index.html")


# ── parse_pttweb ──

PTTWEB_URL = "https://www.pttweb.cc/bbs/C_Chat/M.test"

PTTWEB_FIXTURE_HTML = '''<html><head><title>[閒聊] 備份測試 - 看板C_Chat - PTT網頁版</title></head><body>
<h1 class="title"><span itemprop="headline">
    [閒聊] 備份測試<span class="e7-full-title-appended-part"></span></span></h1>
<div class="e7-head">
<div><div class="e7-head-label">看板</div><div class="e7-head-content">C_Chat</div></div>
<div><div class="e7-head-label">作者</div><div class="e7-head-content">tester(測試員)</div></div>
<div><div class="e7-head-label">時間</div><div class="e7-head-content">4周前發表(2026/07/01 15:05),編輯</div></div>
<div><div class="e7-head-label">推噓</div><div class="e7-head-content">19(19推0噓4→)</div></div>
</div>
<div class="e7-main-content" itemprop="articleBody"><span>備份內文第一行</span></div>
<div></div>
<div class="e7-main-content" itemprop="articleBody"><span>第二行
※ 發信站: 批踢踢實業坊(ptt.cc), 來自: 1.2.3.4</span></div>
<div class="e7-container pt-1 pb-1"><div class="e7-left"><div>推</div></div>
<div class="e7-right ml-2"><div class="e7-right-top">
<div class="e7-author"><span itemprop="name"><a><span>alice</span></a></span></div>
<div class="ml-2 e7-ipdatetime1"><span>07/01 15:06, </span>4周前<span class="e7-floor e7-xs">, 1<sup>F</sup></span></div>
</div><div class="e7-right-bottom">
<div class="e7-recommend-message"><div><span>推推</span></div></div>
<div class="e7-ipdatetime2"><span>07/01 15:06</span><span class="e7-floor">, 1<sup>F</sup></span></div>
</div></div></div>
<div class="e7-container pt-1 pb-1"><div class="e7-left"><div>噓</div></div>
<div class="e7-right ml-2"><div class="e7-right-top">
<div class="e7-author"><span itemprop="name"><a><span>bob</span></a></span></div>
</div><div class="e7-right-bottom">
<div class="e7-recommend-message"><div><span>噓</span></div></div>
<div class="e7-ipdatetime2"><span>07/01 15:07</span><span class="e7-floor">, 2<sup>F</sup></span></div>
</div></div></div>
<div class="e7-container pt-1 pb-1"><div class="e7-left"><div>→</div></div>
<div class="e7-right ml-2"><div class="e7-right-top">
<div class="e7-author"><span itemprop="name"><a><span>carol</span></a></span></div>
</div><div class="e7-right-bottom">
<div class="e7-recommend-message"><div><span>路過</span></div></div>
<div class="e7-ipdatetime2"><span>07/01 15:08</span><span class="e7-floor">, 3<sup>F</sup></span></div>
</div></div></div>
</body></html>'''


def test_pttweb_parse_metadata():
    data = parse_pttweb(PTTWEB_FIXTURE_HTML, PTTWEB_URL)
    assert data["title"] == "[閒聊] 備份測試"
    assert data["board"] == "C_Chat"
    assert data["author"] == "tester(測試員)"
    assert data["time"] == "2026/07/01 15:05"
    assert data["backup"] is True


def test_pttweb_parse_body_cut_before_signature():
    data = parse_pttweb(PTTWEB_FIXTURE_HTML, PTTWEB_URL)
    assert data["body"] == "備份內文第一行\n第二行"
    assert "發信站" not in data["body"]


def test_pttweb_counts_from_header():
    # 推噓統計以頁首數字為準（pttweb 長文只會先渲染部分推文）
    data = parse_pttweb(PTTWEB_FIXTURE_HTML, PTTWEB_URL)
    assert data["push_count"] == 19
    assert data["boo_count"] == 0
    assert data["arrow_count"] == 4
    assert data["total"] == 23


def test_pttweb_counts_fallback_to_rendered_pushes():
    html = PTTWEB_FIXTURE_HTML.replace("19(19推0噓4→)", "尚無統計")
    data = parse_pttweb(html, PTTWEB_URL)
    assert data["push_count"] == 1
    assert data["boo_count"] == 1
    assert data["arrow_count"] == 1
    assert data["total"] == 3


def test_pttweb_parse_pushes():
    data = parse_pttweb(PTTWEB_FIXTURE_HTML, PTTWEB_URL)
    assert len(data["pushes"]) == 3
    assert data["pushes"][0] == {"tag": "推", "userid": "alice", "content": "推推", "datetime": "07/01 15:06"}
    assert data["pushes"][1]["userid"] == "bob"
    assert data["pushes"][2]["tag"] == "→"


def test_pttweb_missing_article_raises():
    with pytest.raises(ArticleNotFoundError):
        parse_pttweb("<html><head><title>404</title></head><body>找不到頁面</body></html>", PTTWEB_URL)


WEBPTT_URL = "https://webptt.com/m.aspx?n=bbs/C_Chat/M.test.html"
BEST_URL = "https://www.ptt.best/bbs/C_Chat/M.test.html"
MOPTT_URL = "https://moptt.tw/p/C_Chat.M.test"
MOPTT_HEADER = """<header id="post-header">
<span>作者</span><span>tester</span><span>看板</span><a href="/b/C_Chat">C_Chat</a>
<h1>[閒聊] 備份測試</h1><time>2026/11/29 12:00</time></header>"""
MOPTT_HTML = f"""<article>{MOPTT_HEADER}<div class="whitespace-pre-wrap">第一行
第二行</div><section aria-labelledby="comments-title">
<span>推 <b>12</b></span><span>→ <b>3</b></span><span>噓 <b>1</b></span>
<ol><li><span>1</span><span>推</span><span class="text-push-id">alice</span>
<span class="text-push-text">留言</span><span>11/29 12:01</span></li></ol>
</section></article>"""


@pytest.mark.parametrize("url", [
    "https://example.com/ptt.cc/bbs/C_Chat/M.test.html",
    "https://www.ptt.cc.example.com/bbs/C_Chat/M.test.html",
    "https://www.ptt.cc/bbs/C_Chat/index.html",
])
def test_normalize_requires_official_article(url):
    with pytest.raises(ValueError):
        normalize_ptt_url(url)


def test_webptt_numbered_pushes():
    html = FIXTURE_HTML.replace("推 </span>", "1<sup>F</sup>：推</span>")
    data = parse_ptt(html, WEBPTT_URL)
    assert (data["push_count"], data["boo_count"], data["arrow_count"]) == (1, 1, 1)
    assert data["pushes"][0]["tag"] == "推"


def test_missing_best_page_can_include_age_cookie_script():
    html = '<title>PTT.BEST 批踢踢爆文</title><script>Cookies.set("over18", "1")</script>'
    with pytest.raises(ArticleNotFoundError):
        parse_ptt(html, BEST_URL)


def test_article_title_can_mention_404():
    html = FIXTURE_HTML.replace("Re: [閒聊] 測試", "[問題] 遇到 404")
    assert parse_ptt(html, BEST_URL)["title"] == "[問題] 遇到 404"


def test_moptt_preview_uses_full_counts_and_preserves_line_breaks():
    data = parse_moptt(MOPTT_HTML, MOPTT_URL)
    assert (data["board"], data["author"], data["time"]) == ("C_Chat", "tester", "2026/11/29 12:00")
    assert data["body"] == "第一行\n第二行"
    assert (data["push_count"], data["boo_count"], data["arrow_count"], data["total"]) == (12, 1, 3, 16)
    assert data["pushes"] == [{"tag": "推", "userid": "alice", "content": "留言", "datetime": "11/29 12:01"}]
    attachment = build_full_file(data, MOPTT_URL)
    try:
        assert "推文列表 (1/16則)" in attachment.fp.read().decode()
    finally:
        attachment.close()


def test_moptt_reads_inline_pushes_and_unlinked_board():
    header = MOPTT_HEADER.replace('<a href="/b/C_Chat">C_Chat</a>', '<span>C_Chat</span>')
    html = f"""<article>{header}<div class="whitespace-pre-wrap">內文
※ 發信站: 批踢踢實業坊<div class="push"><span class="push-tag">噓</span>
<span class="push-userid">bob</span><span class="push-content">: 留言</span></div></div></article>"""
    data = parse_moptt(html, MOPTT_URL)
    assert data["board"] == "C_Chat"
    assert data["total"] == data["boo_count"] == 1
    assert data["body"] == "內文"
    assert "留言" not in data["full_raw"]
    assert data["pushes"][0]["content"] == "留言"


@pytest.mark.parametrize(("source_url", "html", "prior_responses"), [
    (URL, FIXTURE_HTML, []),
    (WEBPTT_URL, FIXTURE_HTML, [ArticleNotFoundError()]),
    (BEST_URL, FIXTURE_HTML, [ArticleNotFoundError(), "<html>看板首頁</html>"]),
    (MOPTT_URL, MOPTT_HTML, [ArticleNotFoundError(), ValueError("HTTP 403"), "<html>未收錄</html>"]),
    (PTTWEB_URL, PTTWEB_FIXTURE_HTML, [
        ArticleNotFoundError(), ValueError("連線逾時"), ArticleNotFoundError(), "<html>未收錄</html>",
    ]),
])
def test_command_uses_first_available_article(source_url, html, prior_responses):
    async def run():
        cog = PTT(None)
        cog._fetch_html = AsyncMock(side_effect=[*prior_responses, html])
        interaction = AsyncMock()
        await cog.ptt.callback(cog, interaction, URL + "?from=share#comments")
        expected = [call(URL), *(call(u, backup=True) for u in (WEBPTT_URL, BEST_URL, MOPTT_URL, PTTWEB_URL))]
        assert cog._fetch_html.await_args_list == expected[:len(prior_responses) + 1]
        reply = interaction.followup.send.call_args.kwargs
        embed, view = reply["embed"], reply["view"]
        assert embed.url == view.url == source_url
        link = next(button for button in view.children if button.url)
        assert link.url == source_url
        if source_url == URL:
            assert link.label == "開啟原文"
            assert "備份" not in embed.footer.text
        else:
            site = source_url.split("/")[2].removeprefix("www.")
            assert site in link.label and site in embed.description and site in embed.footer.text
            attachment = build_full_file(view.article_data, view.url)
            try:
                assert f"來源: {site} 備份" in attachment.fp.read().decode()
            finally:
                attachment.close()

    asyncio.run(run())


def test_all_archives_missing_or_wrong_article():
    other_article = '<link rel="canonical" href="https://www.ptt.best/bbs/C_Chat/M.other.html">'
    cog = PTT(None)
    cog._fetch_html = AsyncMock(side_effect=[
        ArticleNotFoundError(), FIXTURE_HTML.replace("C_Chat", "Steam"),
        FIXTURE_HTML.replace("<head>", "<head>" + other_article),
        "<html>沒有這篇文章</html>", ArticleNotFoundError(),
    ])
    with pytest.raises(ArticleNotFoundError, match="各備份站都找不到"):
        asyncio.run(cog._fetch_article(URL))


def test_unreachable_archive_is_reported_separately_from_missing():
    cog = PTT(None)
    cog._fetch_html = AsyncMock(side_effect=[
        ArticleNotFoundError(), ValueError("HTTP 503"), *[ArticleNotFoundError()] * 3,
    ])
    with pytest.raises(ValueError, match=r"無法從 webptt\.com 確認備份"):
        asyncio.run(cog._fetch_article(URL))


def test_official_connection_error_stays_an_error():
    cog = PTT(None)
    cog._fetch_html = AsyncMock(side_effect=ValueError("過18驗證失敗"))
    with pytest.raises(ValueError, match="過18驗證失敗"):
        asyncio.run(cog._fetch_article(URL))
    cog._fetch_html.assert_awaited_once_with(URL)
