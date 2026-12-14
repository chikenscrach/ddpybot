import asyncio
import io
import logging
import re
from collections import Counter
from urllib.parse import unquote, urljoin, urlsplit

import aiohttp
import discord
from bs4 import BeautifulSoup, Tag
from discord import app_commands
from discord.ext import commands

from core.classes import CogExtension

log = logging.getLogger(__name__)

# 優先用 lxml（較快），異常時退回內建 html.parser（import 時偵測一次即可）
try:
    BeautifulSoup("", "lxml")
    PARSER = "lxml"
except Exception:
    PARSER = "html.parser"

EXAMPLE_URL = "https://www.ptt.cc/bbs/C_Chat/M.1782889510.A.9DF.html"

PTTWEB_URL = "https://www.pttweb.cc/bbs/{board}/{article}"
ARTICLE_URL = re.compile(
    r"(?:https?://)?(?:www\.)?ptt\.cc/bbs/(?P<board>[\w-]+)/"
    r"(?P<article>[A-Z]\.[\w.-]+?)(?:\.html)?(?:[?#][^\s]*)?",
    re.IGNORECASE | re.ASCII,
)

# Embed description 上限 4096，保留緩衝
BODY_DISPLAY_LIMIT = 3800

# 內文與簽名檔/發信站資訊的分界標記
BODY_SPLIT_MARKERS = ["※ 發信站:", "※ 文章網址:", "※ 編輯:"]


class ArticleNotFoundError(ValueError):
    """此來源找不到指定文章。"""


def cut_body(full_raw: str) -> str:
    """切出純內文（去掉 ※ 發信站之後的簽名檔區塊）"""
    cut = min((full_raw.find(m) for m in BODY_SPLIT_MARKERS if m in full_raw), default=len(full_raw))
    return full_raw[:cut].strip()


def _article_parts(url: str) -> dict[str, str]:
    match = ARTICLE_URL.fullmatch(url.strip())
    if not match:
        raise ValueError(f"請提供正確的 PTT 文章網址，例如 {EXAMPLE_URL}")
    return match.groupdict()


def ptt_to_pttweb_url(url: str) -> str:
    return PTTWEB_URL.format(**_article_parts(url))


def normalize_ptt_url(url: str) -> str:
    """取得 PTT 原文網址，去除分享參數和頁內錨點。"""
    return "https://www.ptt.cc/bbs/{board}/{article}.html".format(**_article_parts(url))


def _article_soup(html: str, url: str) -> BeautifulSoup:
    soup = BeautifulSoup(html, PARSER)
    if urlsplit(url).hostname not in {"ptt.cc", "www.ptt.cc"}:
        canonical = soup.select_one('link[rel~="canonical"][href]')
        if canonical and unquote(urljoin(url, canonical["href"])) != unquote(url):
            raise ArticleNotFoundError("備份頁面的網址與指定文章不符")
    return soup


def parse_ptt(html: str, url: str) -> dict:
    """
    解析 PTT 文章 HTML
    回傳 dict 包含:
    - author, board, title, time
    - body (完整內文,不含推文與meta, 已去除發信站之後)
    - full_raw (去除 push/meta 後的原始 main-content 文字)
    - push_count, boo_count, arrow_count, total
    - pushes: List[{tag, userid, content, datetime}]
    """
    soup = _article_soup(html, url)

    # 判斷是否為 404 / 被刪除
    title_tag = soup.find("title")
    main = soup.find(id="main-content")
    if not main:
        if title_tag and "404" in title_tag.text:
            raise ArticleNotFoundError("文章不存在或已被刪除 (404)")
        # 有可能是 over18 攔截頁
        if soup.select_one('#over18-modal, form[action*="/ask/over18"]') or "年滿十八歲" in soup.get_text():
            raise ValueError("站台回傳年齡驗證頁面，無法讀取文章。")
        raise ArticleNotFoundError("找不到文章主體，可能是已被刪除或網址錯誤")

    # === Meta 萃取，取完即移除，之後取內文才乾淨 ===
    author = board = title = time_str = ""
    for div in main.select("div.article-metaline, div.article-metaline-right"):
        tag_span = div.find("span", class_="article-meta-tag")
        val_span = div.find("span", class_="article-meta-value")
        if tag_span and val_span:
            t = tag_span.get_text(strip=True)
            v = val_span.get_text(strip=True)
            if t == "作者":
                author = v
            elif t == "看板":
                board = v
            elif t == "標題":
                title = v
            elif t == "時間":
                time_str = v
        div.decompose()

    pushes = _take_ptt_pushes(main)
    return _article_data(
        url, author, board, title or (title_tag.text if title_tag else ""),
        time_str, main.get_text().strip(), pushes,
    )


def _take_ptt_pushes(main: Tag) -> list[dict]:
    """取出 PTT 格式推文，並從內文節點移除。"""
    pushes: list[dict] = []

    for push_div in main.find_all("div", class_="push"):
        tag_span = push_div.find("span", class_="push-tag")
        if tag_span:
            userid_span = push_div.find("span", class_="push-userid")
            content_span = push_div.find("span", class_="push-content")
            datetime_span = push_div.find("span", class_="push-ipdatetime")

            # WEB批踢踢會在推噓符號前加上「1F：」等樓層資訊。
            tag_raw = re.sub(r"^\d+F[：:]\s*", "", tag_span.get_text(strip=True))
            userid = userid_span.get_text(strip=True) if userid_span else "?"
            ipdatetime = datetime_span.get_text(strip=True) if datetime_span else ""

            # push-content 格式通常是 ": 內容"，移除前導冒號
            content = ""
            if content_span:
                c_text = content_span.get_text()
                content = (c_text[1:] if c_text.startswith(":") else c_text).strip()

            pushes.append({
                "tag": tag_raw,
                "userid": userid,
                "content": content,
                "datetime": ipdatetime
            })
        push_div.decompose()
    return pushes


def _article_data(
    url: str, author: str, board: str, title: str, time_str: str, full_raw: str,
    pushes: list[dict], counts: tuple[int, int, int] | None = None,
) -> dict:
    if counts is None:
        votes = Counter(p["tag"] for p in pushes)
        counts = votes["推"], votes["噓"], len(pushes) - votes["推"] - votes["噓"]
    push_count, boo_count, arrow_count = counts

    return {
        "url": url,
        "author": author,
        "board": board,
        "title": title or "PTT 文章",
        "time": time_str,
        "body": cut_body(full_raw),
        "full_raw": full_raw,
        "push_count": push_count,
        "boo_count": boo_count,
        "arrow_count": arrow_count,
        "total": sum(counts),
        "pushes": pushes
    }


def parse_pttweb(html: str, url: str) -> dict:
    """
    解析 pttweb.cc 備份頁 HTML（伺服器端渲染的 Vuetify 頁面），
    回傳與 parse_ptt 相同結構的 dict，並多帶 backup=True 標記。

    注意：pttweb 對留言很多的文章只會先渲染部分推文（其餘靠 JS 載入），
    推噓統計改採頁首「推噓」欄位的數字，pushes 列表則是抓得到的部分。
    """
    soup = _article_soup(html, url)
    headline = soup.find("span", itemprop="headline")
    body_blocks = soup.select("div.e7-main-content")
    if not headline or not body_blocks:
        raise ArticleNotFoundError("pttweb.cc 上沒有這篇文章的備份")

    title = headline.get_text(strip=True)

    # === 頁首 metadata：e7-head-label / e7-head-content 成對出現（元素可能是 span 或 div） ===
    author = board = time_str = ""
    counts = None
    for label in soup.select(".e7-head-label"):
        key = label.get_text(strip=True)
        content_el = label.find_next(class_="e7-head-content")
        val = content_el.get_text(" ", strip=True) if content_el else ""
        if key == "看板":
            board = val
        elif key == "作者":
            author = val
        elif key == "時間":
            # 例: "4周前 發表 (2026/07/01 15:05) , 編輯" → 取括號內的絕對時間
            m = re.search(r"\((\d{4}/\d{1,2}/\d{1,2} \d{1,2}:\d{2})\)", val)
            time_str = m.group(1) if m else val
        elif key == "推噓":
            # 例: "19 ( 19 推 0 噓 4 → )"，get_text 合併節點時會插入空白
            m = re.search(r"(\d+)\s*推\s*(\d+)\s*噓\s*(\d+)\s*→", val)
            if m:
                counts = tuple(int(x) for x in m.groups())

    # === 內文：文章本體被切成多個 e7-main-content 區塊，依序串回 ===
    full_raw = "\n".join(b.get_text() for b in body_blocks).strip()

    # === 推文：每列是含 e7-left(推/噓/→) 與 e7-right(作者/內容/時間) 的容器 ===
    pushes: list[dict] = []
    for left in soup.select("div.e7-left"):
        row = left.parent
        if not row:
            continue
        author_div = row.select_one(".e7-author")
        msg_div = row.select_one(".e7-recommend-message")
        if not author_div and not msg_div:
            continue  # 非推文列的版面容器

        tag_raw = left.get_text(strip=True)
        # ipdatetime2 的第一個 span 是乾淨的 "MM/DD HH:MM"，ipdatetime1 會混入相對時間與樓層
        dt_span = row.select_one(".e7-ipdatetime2 span") or row.select_one(".e7-ipdatetime1 span")
        ipdatetime = dt_span.get_text(strip=True).rstrip(",").strip() if dt_span else ""

        pushes.append({
            "tag": tag_raw,
            "userid": author_div.get_text(strip=True) if author_div else "?",
            "content": msg_div.get_text(strip=True) if msg_div else "",
            "datetime": ipdatetime
        })

    data = _article_data(url, author, board, title, time_str, full_raw, pushes, counts)
    data["backup"] = True
    return data


def parse_moptt(html: str, url: str) -> dict:
    soup = _article_soup(html, url)
    header = soup.select_one("article #post-header")
    body = soup.select_one("article > .whitespace-pre-wrap")
    if header is None or body is None:
        raise ArticleNotFoundError("Mo PTT 上找不到指定文章")
    meta = {}
    for label in header.find_all("span", string=["作者", "看板"]):
        value = label.find_next_sibling()
        if value:
            meta[label.string] = value.get_text(strip=True)
    title = header.find("h1")
    if not title or not meta.get("看板"):
        raise ArticleNotFoundError("Mo PTT 缺少文章標題或看板")
    time_el = header.find("time")

    # 有些備份直接在內文保留原站的推文，其他頁面則單獨顯示回應區。
    pushes = _take_ptt_pushes(body)
    counts = None
    comments = soup.select_one('article section[aria-labelledby="comments-title"]')
    if comments:
        if not pushes:
            for row in comments.select("ol li"):
                user = row.select_one(".text-push-id")
                content = row.select_one(".text-push-text")
                if user is None or content is None:
                    continue
                tag = user.find_previous_sibling("span")
                timestamp = content.find_next_sibling("span")
                pushes.append({
                    "tag": tag.get_text(strip=True) if tag else "→",
                    "userid": user.get_text(strip=True),
                    "content": content.get_text().strip(),
                    "datetime": timestamp.get_text(strip=True) if timestamp else "",
                })
        # 回應區只預先顯示部分留言，統計採用整篇文章的數字。
        votes = {}
        for number in comments.select("span > b"):
            match = re.fullmatch(r"([推噓→])\s*([\d,]+)", number.parent.get_text(strip=True))
            if match:
                votes[match[1]] = int(match[2].replace(",", ""))
        if votes.keys() >= {"推", "噓", "→"}:
            counts = votes["推"], votes["噓"], votes["→"]

    data = _article_data(
        url, meta.get("作者", ""), meta["看板"],
        title.get_text(strip=True), time_el.get_text(strip=True) if time_el else "",
        body.get_text().strip(), pushes, counts,
    )
    data["backup"] = True
    return data


# 先試提供完整 PTT 格式內文與推文的站台，舊站留作最後備援。
BACKUP_SITES = (
    ("https://webptt.com/m.aspx?n=bbs/{board}/{article}.html", parse_ptt),
    ("https://www.ptt.best/bbs/{board}/{article}.html", parse_ptt),
    ("https://moptt.tw/p/{board}.{article}", parse_moptt),
    (PTTWEB_URL, parse_pttweb),
)


def _backup_source(data: dict) -> str:
    return urlsplit(data["url"]).netloc.removeprefix("www.") if data.get("backup") else ""


def build_main_embed(data: dict, url: str) -> discord.Embed:
    # 顏色邏輯: 推多綠色，噓多紅色
    if data["boo_count"] > data["push_count"]:
        color = 0xE74C3C
    elif data["push_count"] > data["boo_count"]:
        color = 0x2ECC71
    else:
        color = 0x3498DB

    body = data["body"] or "(無內文或僅有圖片連結)"
    truncated = len(body) > BODY_DISPLAY_LIMIT
    if truncated:
        display_body = body[:BODY_DISPLAY_LIMIT] + "\n\n...（內文過長，已截斷，完整版請看附檔）"
    else:
        display_body = body

    source = _backup_source(data)
    if source:
        display_body = f"⚠️ **原站找不到這篇文章，以下為 {source} 備份**\n\n" + display_body

    embed = discord.Embed(
        title=data["title"][:256],  # title limit 256
        url=url,
        description=display_body,
        color=color
    )
    embed.add_field(name="看板", value=data["board"] or "未知", inline=True)
    embed.add_field(name="作者", value=data["author"][:1024] or "未知", inline=True)
    embed.add_field(name="時間", value=data["time"] or "未知", inline=True)

    embed.add_field(
        name="📊 推噓統計",
        value=(
            f"👍 推: **{data['push_count']}**\n"
            f"👎 噓: **{data['boo_count']}**\n"
            f"➡️ →: **{data['arrow_count']}**\n"
            f"💬 總留言: **{data['total']}**"
        ),
        inline=False
    )

    footer_text = f"PTT {data['board']} | 推:{data['push_count']} 噓:{data['boo_count']} →:{data['arrow_count']}"
    if source:
        footer_text += f" | 資料來源: {source} 備份"
    if len(data["pushes"]) < data["total"]:
        footer_text += f" | 可列出 {len(data['pushes'])}/{data['total']} 則留言"
    if truncated:
        footer_text += " | 內文已截斷"
    embed.set_footer(text=footer_text)

    return embed


def build_full_file(data: dict, url: str) -> discord.File:
    """組出完整內文 txt 附檔 (指令自動附檔與「完整內文檔」按鈕共用)"""
    pushes_text = "\n".join(
        f"{p['tag']} {p['userid']}: {p['content']} {p['datetime']}" for p in data["pushes"]
    )
    sep = "-" * 30
    source = _backup_source(data)
    source_line = f"來源: {source} 備份\n" if source else ""
    shown = str(len(data["pushes"]))
    if len(data["pushes"]) < data["total"]:
        shown += f"/{data['total']}"
    combined = (
        f"{source_line}"
        f"標題: {data['title']}\n"
        f"看板: {data['board']}\n"
        f"作者: {data['author']}\n"
        f"時間: {data['time']}\n"
        f"網址: {url}\n"
        f"{sep}\n"
        f"推: {data['push_count']} 噓: {data['boo_count']} →: {data['arrow_count']} 總計: {data['total']}\n"
        f"{sep}\n"
        f"【內文】\n{data['body']}\n"
        f"{sep}\n"
        f"【完整原始內文(含簽名等)】\n{data['full_raw']}\n"
        f"{sep}\n"
        f"【推文列表 ({shown}則)】\n{pushes_text}\n"
    )
    filename = re.sub(r'[\\/:*?"<>|\s]+', "_", f"ptt_{data['board']}_{data['title'][:20]}") + ".txt"
    return discord.File(io.BytesIO(combined.encode("utf-8")), filename=filename)


class AutoDisableView(discord.ui.View):
    """timeout 後自動停用按鈕並更新訊息 (連結按鈕不停用)"""

    def __init__(self, timeout: float):
        super().__init__(timeout=timeout)
        self.message: discord.Message | None = None

    async def on_timeout(self):
        for child in self.children:
            if isinstance(child, discord.ui.Button) and child.style == discord.ButtonStyle.link:
                continue
            child.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


class PushPaginatorView(AutoDisableView):
    PER_PAGE = 15

    def __init__(self, data: dict, author_id: int):
        super().__init__(timeout=180)
        self.data = data
        self.pushes = data["pushes"]
        self.author_id = author_id
        self.page = 0

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("只有開啟這份推文列表的人可以翻頁。", ephemeral=True)
            return False
        return True

    def get_total_pages(self):
        if not self.pushes:
            return 1
        return (len(self.pushes) - 1) // self.PER_PAGE + 1

    def get_embed(self) -> discord.Embed:
        total_pages = self.get_total_pages()
        start = self.page * self.PER_PAGE
        slice_pushes = self.pushes[start:start + self.PER_PAGE]

        lines = []
        for p in slice_pushes:
            tag = p["tag"]
            if "推" in tag:
                prefix = "⭕ 推"
            elif "噓" in tag:
                prefix = "❌ 噓"
            else:
                prefix = "➡️ →"
            # 避免內容過長
            content = p["content"]
            if len(content) > 80:
                content = content[:80] + "…"
            lines.append(f"`{prefix}` **{p['userid']}**: {content}\n   {p['datetime']}")

        desc = "\n\n".join(lines) if lines else "無推文"
        # Discord description limit 4096
        if len(desc) > 4000:
            desc = desc[:4000] + "\n..."

        embed = discord.Embed(
            title=f"💬 推文列表 - {self.data['title'][:50]}",
            description=desc,
            color=0x95A5A6
        )
        embed.set_footer(
            text=f"第 {self.page+1}/{total_pages} 頁 | 總計 {len(self.pushes)} 則"
                 f" | 推:{self.data['push_count']} 噓:{self.data['boo_count']} →:{self.data['arrow_count']}"
        )
        return embed

    @discord.ui.button(label="上一頁", style=discord.ButtonStyle.secondary, emoji="⬅️")
    async def prev_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.page > 0:
            self.page -= 1
        await interaction.response.edit_message(embed=self.get_embed(), view=self)

    @discord.ui.button(label="下一頁", style=discord.ButtonStyle.secondary, emoji="➡️")
    async def next_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.page < self.get_total_pages() - 1:
            self.page += 1
        await interaction.response.edit_message(embed=self.get_embed(), view=self)


class PTTMainView(AutoDisableView):
    def __init__(self, article_data: dict, url: str):
        super().__init__(timeout=300)
        self.article_data = article_data
        self.url = url

        # 連結按鈕 (Link Button 必須用 add_item)
        source = _backup_source(article_data)
        link_label = f"開啟備份 ({source})" if source else "開啟原文"
        self.add_item(discord.ui.Button(label=link_label, url=url, style=discord.ButtonStyle.link, emoji="🔗"))

    @discord.ui.button(label="推文列表", style=discord.ButtonStyle.primary, emoji="💬")
    async def show_pushes(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.article_data["pushes"]:
            return await interaction.response.send_message("此文章目前沒有任何推文。", ephemeral=True)

        paginator = PushPaginatorView(self.article_data, interaction.user.id)
        await interaction.response.send_message(embed=paginator.get_embed(), view=paginator)
        paginator.message = await interaction.original_response()

    @discord.ui.button(label="完整內文檔", style=discord.ButtonStyle.secondary, emoji="📄")
    async def show_full(self, interaction: discord.Interaction, button: discord.ui.Button):
        file = build_full_file(self.article_data, self.url)
        await interaction.response.send_message(f"📄 **{self.article_data['title']}** 完整內文", file=file, ephemeral=True)


class PTT(CogExtension):
    """PTT 文章抓取"""

    # 連線層暫時性錯誤（DNS 失敗、TLS 握手瞬斷等）的最大嘗試次數
    FETCH_RETRIES = 3

    def __init__(self, bot: commands.Bot):
        super().__init__(bot)
        self.session: aiohttp.ClientSession | None = None

    async def cog_load(self):
        timeout = aiohttp.ClientTimeout(total=20)
        self.session = aiohttp.ClientSession(timeout=timeout, cookie_jar=aiohttp.CookieJar())

    async def cog_unload(self):
        if self.session:
            await self.session.close()

    async def _fetch_html(self, url: str, *, backup: bool = False) -> str:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8"
        }
        cookies = None if backup else {"over18": "1"}
        attempts = 1 if backup else self.FETCH_RETRIES
        timeout = aiohttp.ClientTimeout(total=8) if backup else self.session.timeout

        last_err: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                async with self.session.get(url, headers=headers, cookies=cookies, timeout=timeout) as resp:
                    if resp.status in (404, 410):
                        raise ArticleNotFoundError(f"找不到此文章 (HTTP {resp.status})")
                    if resp.status != 200:
                        raise ValueError(f"抓取失敗，HTTP狀態碼: {resp.status}")
                    html = await resp.text()
                    # 如果被導到 over18 驗證頁，但我們已帶 cookie，若還是驗證頁代表看板可能有問題
                    if 'id="over18-modal"' in html or ("ask/over18" in str(resp.url) and "main-content" not in html):
                        # 多數情況帶 cookie 就過，若仍失敗，拋錯
                        if "main-content" not in html:
                            raise ValueError("過18驗證失敗，可能是 PTT 暫時阻擋或網址錯誤")
                    return html
            except (aiohttp.ClientConnectionError, asyncio.TimeoutError) as e:
                # 連線層的暫時性錯誤（DNS、TLS 握手瞬斷）重試幾次再放棄
                last_err = e
                if attempt < attempts:
                    log.warning("PTT 連線失敗 (第 %d/%d 次): %s，稍後重試", attempt, attempts, e)
                    await asyncio.sleep(attempt)  # 1s、2s 漸進等待
            except aiohttp.ClientError as e:
                log.warning(f"PTT fetch ClientError: {e}")
                raise ValueError(f"網路連線錯誤: {e}") from e

        if isinstance(last_err, asyncio.TimeoutError):
            raise ValueError(f"連線逾時（已嘗試 {attempts} 次），請稍後再試")
        raise ValueError(f"網路連線錯誤（已嘗試 {attempts} 次）: {last_err}")

    async def _fetch_article(self, url: str) -> dict:
        try:
            html = await self._fetch_html(url)
            return await asyncio.to_thread(parse_ptt, html, url)
        except ArticleNotFoundError:
            pass

        parts = _article_parts(url)
        unavailable = []
        for template, parser in BACKUP_SITES:
            backup_url = template.format(**parts)
            site = urlsplit(backup_url).netloc.removeprefix("www.")
            try:
                html = await self._fetch_html(backup_url, backup=True)
                data = await asyncio.to_thread(parser, html, backup_url)
                if data["board"].casefold() != parts["board"].casefold():
                    continue
                data["backup"] = True
                return data
            except ArticleNotFoundError:
                continue
            except ValueError as exc:
                log.warning("讀取 %s 備份失敗：%s", site, exc)
            except Exception:
                log.exception("解析 %s 備份失敗", site)
            unavailable.append(site)

        if unavailable:
            sites = "、".join(unavailable)
            raise ValueError(f"原站找不到這篇文章，且無法從 {sites} 確認備份。請稍後再試。")
        raise ArticleNotFoundError("原站與各備份站都找不到這篇文章。")

    @app_commands.command(name="ptt", description="抓取PTT文章完整內文與推噓統計")
    @app_commands.describe(url=f"PTT 文章網址，例如 {EXAMPLE_URL}")
    async def ptt(self, interaction: discord.Interaction, url: str):
        # 網址驗證在 defer 之前完成，錯誤訊息才能維持 ephemeral
        try:
            url = normalize_ptt_url(url)
        except ValueError as ve:
            return await interaction.response.send_message(f"❌ {ve}", ephemeral=True)

        await interaction.response.defer(thinking=True)

        try:
            data = await self._fetch_article(url)
        except ValueError as ve:
            return await interaction.followup.send(f"❌ {ve}")
        except Exception:
            log.exception("PTT 解析失敗")
            return await interaction.followup.send("❌ 解析文章時發生未知錯誤，請通知管理員。")

        display_url = data["url"]
        embed = build_main_embed(data, display_url)
        view = PTTMainView(data, display_url)

        files = []
        # 若內文超過顯示上限，自動附上完整文字檔
        if len(data["body"]) > BODY_DISPLAY_LIMIT or len(data["full_raw"]) > BODY_DISPLAY_LIMIT:
            files.append(build_full_file(data, display_url))

        if files:
            msg = await interaction.followup.send(embed=embed, view=view, files=files)
        else:
            msg = await interaction.followup.send(embed=embed, view=view)
        view.message = msg


async def setup(bot: commands.Bot):
    await bot.add_cog(PTT(bot))
