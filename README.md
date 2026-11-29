# DDPYBOT

![Bot Status](https://img.shields.io/badge/Status-Online-success)
![Python Version](https://img.shields.io/badge/Python-3.12-blue)
![discord.py](https://img.shields.io/badge/discord.py-2.7.1-blueviolet)
![Package Manager](https://img.shields.io/badge/uv-package%20manager-orange)

DDPYBOT 是以 `discord.py` 開發的多功能 Discord Bot，整合 AI 對話、YouTube／Bilibili 音樂播放、地震資訊、PTT 文章、Danbooru 圖片、社群互動與 Bot owner 專用 Dashboard。

專案採分層與模組化設計，將 Discord 指令、外部服務、共用工具、互動元件與資料存取拆分，方便維護與擴充。

## 主要功能

- **AI 對話**：OpenRouter / Groq，多輪上下文、引用訊息與圖片輸入。
- **音樂播放**：YouTube／Bilibili 點歌、YouTube 播放清單、佇列與順位調整、單曲／清單循環、播放紀錄與快速重播、本機快取與 FFmpeg 播放。
- **資訊查詢**：中央氣象署地震資訊、PTT 文章與 Danbooru 圖片。使用 `/ptt` 貼上原文網址，原站找不到文章時會依序查詢 WEB批踢踢、PTT.BEST、Mo PTT 鄉公所及 pttweb.cc。回覆和文字檔會標示實際來源。
- **社群功能**：每日隨機標記、排行榜、統計與管理指令。
- **啟動通知**：各伺服器可指定通知頻道，機器人每次啟動時通知一次，也可停用。
- **互動介面**：Discord Buttons、Views、分頁與系統資訊面板。
- **Owner Dashboard**：Discord OAuth2 登入、狀態總覽、Ping 分析、音樂控制、播放紀錄與設定管理。
- **部署與維運**：Docker Compose、旋轉日誌、pytest、Ruff 與 GitHub Actions CI。

## 快速開始

### Docker（推薦）

```bash
cp .env.example .env
cp setting.json.example setting.json
docker compose up -d --build
```

### 本機執行

建議使用 Python 3.12、[uv](https://docs.astral.sh/uv/)、FFmpeg；音樂功能另建議安裝 Deno。

```bash
cp .env.example .env
cp setting.json.example setting.json
uv sync
uv run python main.py
```

至少需要在 `.env` 設定 `TOKEN`。AI、地震與 Dashboard 等功能會依啟用項目需要額外 API Key 或 OAuth2 設定。

### YouTube／Bilibili 點歌

加入語音頻道後，使用 `/play url:影片網址` 點歌，或 `/playnext url:影片網址` 插播。

| 平台 | 支援網址 |
| --- | --- |
| YouTube | watch、youtu.be、Shorts、播放清單 |
| Bilibili | `https://www.bilibili.com/video/BV…`、`https://www.bilibili.com/video/av…`、`https://b23.tv/…` |
| Bilibili 指定分 P | 在影片網址加上 `?p=2` 等正整數編號 |

Bilibili 每次加入一個分 P；未指定時播放第一 P，不會自動加入整部合集。不同分 P 各自快取，播放紀錄也會保留分 P，方便重播。目前不支援 Bilibili 收藏夾、合集列表、番劇、直播或互動影片。

沿用現有 yt-dlp 下載與 FFmpeg 播放流程，優先選擇可用音訊，不增加轉碼步驟。一般公開影片不需新增設定；需要登入的影片可在 `MUSIC.cookies_file` 指定含 Bilibili cookies 的 Netscape 格式檔案。若同時使用 YouTube cookies，請在同一檔案保留兩個平台的記錄；此設定只接受一個檔案。影片仍須符合網站的登入、地區與存取限制，並沿用現有歌曲長度、檔案大小及快取限制。

### 調整待播順序

與 Bot 在同一個語音頻道時，可使用 `/move source:歌曲編號 destination:新順位` 移動待播歌曲。編號與「播放清單」按鈕及 `/queue` 顯示的一致，從 1 開始，跨頁接續編號；正在播放的歌曲不列入。

- `/move source:9 destination:2`：將第 9 首插入第 2 位，原本第 2～8 首依序後移。
- `/move source:6 destination:7`：將第 6 首移到第 7 位，原本第 7 首往前移到第 6 位。

移動不會中斷目前的播放或暫停狀態。操作後可重新開啟清單查看新順序；編號以執行指令當下的待播清單為準，若期間已換歌或有人調整清單，請重新查看編號。

### 音樂播放紀錄

- `/history`：分頁查看自己在目前伺服器的播放紀錄。
- `/history user:@成員`：查看該成員在目前伺服器的播放紀錄。
- 在紀錄下拉選單選歌，即可將歌曲重新加入待播清單，不必再次輸入網址。重新點播會記在操作人的名下，並沿用一般點歌的語音頻道、Bot 權限及佇列容量檢查。

紀錄從更新後歌曲實際開始播放時累積；單曲循環只記錄第一次播放，後續自動重播與暫停後繼續播放不會新增紀錄。清單循環的每次開始及手動重新點播仍會新增紀錄。只有排入佇列、下載失敗或尚未開始播放的歌曲不會列入，也無法補回更新前的紀錄。

資料存於 `data/music_history.db`，重啟及清理音樂快取後仍會保留，現有 Docker Compose 的 `data/` 掛載也會保存紀錄。Owner Dashboard 的音樂頁可依伺服器與點歌者篩選、分頁查看紀錄；紀錄區不提供快速播放。

### 啟動通知

具有「管理伺服器」權限的成員可使用：

- `/startupnotify action:set channel:#通知頻道`：設定或更換通知頻道，下次啟動時發送通知。
- `/startupnotify action:disable`：停用此伺服器的啟動通知。

預設停用，每個伺服器各自保存一個文字頻道；Bot 需要在該頻道擁有「查看頻道」與「傳送訊息」權限。設定存於 `data/startup_notifications.db`，現有 Docker Compose 的 `data/` 掛載會保留設定。Discord 重新連線或重載模組不會重複通知；頻道被刪除或無法發送時會記錄日誌，不影響其他伺服器。

## 文件

完整文件集中於 [GitHub Wiki](https://github.com/chikenscrach/ddpybot/wiki)。

| 文件 | 內容 |
| --- | --- |
| [文件首頁](https://github.com/chikenscrach/ddpybot/wiki) | 文件導覽與功能概覽 |
| [指令參考](https://github.com/chikenscrach/ddpybot/wiki/Commands) | Slash / Hybrid / Prefix 指令 |
| [設定指南](https://github.com/chikenscrach/ddpybot/wiki/Configuration) | `.env`、`setting.json`、音樂參數 |
| [音樂與 YouTube](https://github.com/chikenscrach/ddpybot/wiki/Music-and-YouTube) | 播放行為、快取、cookies、PO Token |
| [Owner Dashboard](https://github.com/chikenscrach/ddpybot/wiki/Dashboard) | OAuth2、頁面功能、Docker 啟用與安全模型 |
| [部署指南](https://github.com/chikenscrach/ddpybot/wiki/Deployment) | Docker、本機部署、Discord 權限 |
| [架構與開發](https://github.com/chikenscrach/ddpybot/wiki/Architecture-and-Development) | 專案結構、技術棧、測試、CI、日誌 |

## 開發

```bash
uv sync --locked --dev
uv run --locked ruff check .
SETTING_PATH=setting.json.example uv run --locked pytest
```

CI 會在推送 `main` 與 Pull Request 時執行 Ruff 與 pytest。更多資訊請見 [架構與開發](https://github.com/chikenscrach/ddpybot/wiki/Architecture-and-Development)。
