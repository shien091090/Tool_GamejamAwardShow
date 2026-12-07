# Game Jam 頒獎秀 設定化 + 動畫外掛化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把桌面 `GameJamAward` 的寫死版頒獎系統重做成: 網頁控制台可設定一切、每次活動一份活動檔、每套動畫是獨立 HTML 外掛。

**Architecture:** Python 標準函式庫伺服器(`app/` 套件)提供活動檔 API、檔案上傳、SSE 指令通道, 並開兩個 Chrome `--app` 視窗(控制台 / 投影)。投影頁外殼 `stage/` 以 iframe 載入 `anims/<id>/index.html`, 雙方以 postMessage 溝通; 每套動畫引用共用 `kit/award-kit.js`。

**Tech Stack:** Python 3 stdlib(http.server, unittest), vanilla HTML/CSS/JS(Web Animations API, Web Audio), Chrome(DevTools 協定做全螢幕切換與瀏覽器端測試)。

**Spec:** `docs/superpowers/specs/2026-12-07-configurable-award-show-design.md`

## Global Constraints

- 不裝任何 Python 套件, 不用前端框架或建置工具
- 伺服器埠 `8791`, `ThreadingHTTPServer.allow_reuse_address = False`; 不可用 8770
- 投影 Chrome: 獨立 profile `%TEMP%\gamejam-award-chrome`, `--app` + `--start-fullscreen` + `--remote-debugging-port=9231` + `--autoplay-policy=no-user-gesture-required`; 開在非主螢幕(無則主螢幕)
- 控制台 Chrome: 另一個獨立 profile `%TEMP%\gamejam-award-console`, `--app`, 主螢幕
- 全螢幕切換只走 DevTools `Browser.setWindowBounds`(送 F11 不可行)
- 成就卡片 = 一張正方形圖, 系統不疊文字或框; 建議 512×512 以上
- 成就一律人工勾選, 沒有自動規則; 沒有內建圖示庫
- `events/`、`settings.json` 不進 repo
- 頁面內不使用 `alert/confirm/prompt`
- 投影舞台 16:9、字型 Noto Sans TC、深紫配色沿用現行
- 背景音樂署名(Kevin MacLeod, CC BY 4.0)要保留在各 `credits.md` 與 README
- 現行程式來源: `C:\Users\user\Desktop\GameJamAward`(`server.py`, `web/index.html`, `web/audio/`)

## Review Focus

1. 活動資料夾名含中文/空白/特殊字元(例「第二屆 Yile」) → 讀寫、資產 URL 都正常; 含 `..`、`/`、`\` 的名稱要被拒
2. 刪除一個已被某些組勾選的成就 → 各組 `ach` 一併移除, 播放不出錯
3. 組的 `anim` 指向不存在的動畫資料夾 → 控制台標紅, 播放時改用第一套可用動畫
4. 一組 0 個成就 / 15 個成就 → 每套動畫都能播完並回報結束, 不拋錯
5. 播放中切到另一組或回待機 → 前一套的音效立即停止(iframe 移除), 不殘留

---

## 檔案結構

```
start.bat                      pythonw server.py
server.py                      進入點: 建伺服器、開兩個視窗、生命週期
app/__init__.py
app/events.py                  活動檔讀寫、驗證、資產
app/anims.py                   掃描 anims/*/anim.json
app/web.py                     HTTP Handler + SSE + API
app/browser.py                 螢幕偵測、開 Chrome、cdp_call、全螢幕切換
console/index.html, console.css, console.js
stage/index.html               投影外殼(含 stage.js 內嵌或同目錄 stage.js)
kit/award-kit.js, kit/award-kit.css
kit/audio/{sound.json, sfx/*.ogg, music/standby.ogg, credits.md}
kit/demo/{team.png, ach-1.png … ach-10.png}
anims/{slot,cards,fireworks,gacha}/{index.html, anim.json, audio/sound.json, audio/**, credits.md}
tools/migrate_v2.py            第二屆資料 → events/第二屆/
tools/render_cards.html        遷移用: 用現行 icon 畫正方形卡片
tests/test_events.py, tests/test_web.py, tests/test_browser.py
tests/chrome.py                headless Chrome 測試輔助
docs/ANIM_API.md, README.md, .gitignore
```

---

### Task 1: 活動檔模組

**Files:**
- Create: `app/__init__.py`, `app/events.py`, `.gitignore`
- Test: `tests/test_events.py`

**Interfaces:**
- Produces(`app/events.py`, 全部以 `root: Path`(活動根目錄 `events/`)為第一參數):
  - `list_events(root) -> list[str]`(依修改時間新到舊)
  - `valid_name(name: str) -> bool`(非空、≤60 字、不含 `/ \ : * ? " < > |`、不是 `.`/`..`、不以空白開頭結尾)
  - `new_event(root, name, copy_from: str | None = None) -> dict`(已存在時 `FileExistsError`; 複製時連 `assets/` 一起複製; 空白活動 = `{"title": name, "achievements": [], "groups": [], "vol": 0.8}`)
  - `load_event(root, name) -> dict`, `save_event(root, name, data: dict) -> dict`(save 前呼叫 `normalize`, 寫入用暫存檔再 `os.replace`)
  - `normalize(data) -> dict`: 補齊缺欄位; 每個 achievement `{id, name, card}`、group `{id, name, img, anim, ach}`; 缺 id 時產生 `a<n>`/`g<n>` 不重複; 移除 group.ach 中不存在的成就 id 並去重
  - `save_asset(root, name, kind: "card"|"team", item_id: str, filename: str, data: bytes) -> str`: 副檔名限 `.png .jpg .jpeg .webp .gif`(否則 `ValueError`); 存為 `assets/<kind>-<item_id>-<8碼時間戳>.<ext>`; 回傳相對路徑 `assets/...`
- `.gitignore`: `events/`, `settings.json`, `__pycache__/`

- [ ] **Step 1: 寫失敗測試** `tests/test_events.py`(unittest, 每個測試用 `tempfile.TemporaryDirectory`)
  - `test_valid_name`: `valid_name("第二屆 Yile")` True; `".."`, `"a/b"`, `"a\\b"`, `""`, `" x"` 皆 False
  - `test_new_and_load_roundtrip`: `new_event(r,"第三屆")` 後 `load_event` 的 `title == "第三屆"`, `groups == []`; 再建一次拋 `FileExistsError`
  - `test_copy_from_copies_assets`: 在 A 存一張 card 資產, `new_event(r,"B",copy_from="A")` 後 B 的 `assets/` 有同名檔, event 內容相同
  - `test_normalize_removes_dangling_ach`: groups `[{"id":"g1","ach":["a1","zz","a1"]}]`、achievements `[{"id":"a1"}]` → `ach == ["a1"]`
  - `test_normalize_assigns_ids`: 兩個無 id 成就 → id 不同且以 `a` 開頭
  - `test_save_asset_rejects_ext`: `.exe` 拋 `ValueError`; `.PNG` 可存, 回傳以 `assets/card-a1-` 開頭
  - `test_list_events_sorted`: 建 A 再建 B 並存檔 → `list_events` 首項為 B
- [ ] **Step 2:** Run `python -m unittest tests.test_events -v` → FAIL(ImportError)
- [ ] **Step 3:** 實作 `app/events.py` 各函式
- [ ] **Step 4:** Run `python -m unittest tests.test_events -v` → 全 PASS
- [ ] **Step 5:** Commit `[feat] [頒獎秀] 新增活動檔讀寫與資產管理模組`

### Task 2: 動畫掃描 + HTTP API + SSE

**Files:**
- Create: `app/anims.py`, `app/web.py`
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: Task 1 全部函式
- Produces:
  - `app/anims.py`: `list_anims(anims_dir: Path) -> list[dict]` → `[{id, name, maxAch}]`(id = 資料夾名, 依資料夾名排序; `anim.json` 壞掉或缺 `index.html` 的跳過)
  - `app/web.py`: `make_server(root_dir: Path, port: int, on_command=None, events_dir: Path|None=None, anims_dir: Path|None=None, settings_path: Path|None=None) -> ThreadingHTTPServer`; `root_dir` 為專案根(底下有 `events/ console/ stage/ kit/ anims/`), 三個可選參數供測試把活動、動畫、設定檔指到暫存目錄, 伺服器物件上掛 `server.app` (`App` 實例), 含 `current: str|None`、`broadcast(role, msg) -> int`、`clients(role) -> int`、`last_console_seen: float`
  - 路由(JSON 皆 UTF-8):
    - `GET /` → 302 `/console/`; 靜態: `/console/ /stage/ /kit/ /anims/`
    - `GET /events/<name>/<path>` → 該活動檔案(用 `valid_name` + 路徑必須在活動資料夾內)
    - `GET /api/state` → `{events: [...], current, event: <dict|null>, anims: [...]}`
    - `POST /api/event/new` body `{name, copyFrom?}` → 200 `{ok:true}` 並設為 current; 名稱無效 400, 已存在 409
    - `POST /api/event/open` body `{name}` → 設 current, 404 若不存在
    - `POST /api/event/save` body = 完整 event dict → normalize 後存 current, 回傳存後內容
    - `POST /api/upload?kind=card|team&id=<id>` header `X-Filename`(URL-encoded) body=原始位元組 → `{path}`; 上限 20 MB(413)
    - `GET /api/play/<group_id>` → `{team, teamImg, achievements:[{name, card}], allAchievements:[{name, card}], total, anim}`; 圖片路徑轉成 `/events/<current>/<path>` URL; `anim` 不在 `list_anims` 時換成第一套
    - `POST /api/cmd` body `{cmd, ...}` → `cmd ∈ {play, standby, mute, setvol}` 轉發 `broadcast("stage", body)` 並回 `{clients:n}`; `cmd ∈ {fullscreen, openStage}` 呼叫 `on_command(body)` 回傳其 dict
    - `GET /api/sse?role=stage|console` → text/event-stream, 每 10 秒 `: ping`; console 連線期間每次 ping 更新 `last_console_seen`
  - current 活動名稱與音量另存 `settings.json`(`{"current": name}`); 啟動時讀回

- [ ] **Step 1: 寫失敗測試** `tests/test_web.py`: `setUp` 建暫存專案根(放一個假 `anims/a1/anim.json`+`index.html`、`anims/bad/`無 index), `make_server(root, 0)` 開 thread, 用 `urllib.request` 打 API
  - `test_anims_listing`: `/api/state` 的 anims 只有 `a1`
  - `test_new_open_save_state`: new `"第二屆 Yile"` → state.current 是它; save 一個含 1 成就 1 組的 event → state.event 一致
  - `test_new_rejects_bad_name`: `"../x"` → 400; 重複 → 409
  - `test_upload_and_serve`: upload card `a1` PNG 位元組, 回傳 path; `GET /events/<url-encoded name>/<path>` 內容相同; `/events/<name>/../settings.json` → 404
  - `test_play_payload_fallback_anim`: 組 anim=`"nope"` → `/api/play/g1` 的 `anim == "a1"`, achievements 的 card 為 `/events/...` URL, `total` = 成就總數
  - `test_cmd_broadcast`: 開一個 `role=stage` SSE 連線(socket 讀), POST `{cmd:"play", g:"g1"}` → 回 `clients == 1`, SSE 收到該 JSON
- [ ] **Step 2:** Run `python -m unittest tests.test_web -v` → FAIL
- [ ] **Step 3:** 實作 `app/anims.py`、`app/web.py`(Handler 沿用現行 `server.py` 的 SSE 寫法與 `Cache-Control: no-store`)
- [ ] **Step 4:** Run `python -m unittest discover tests -v` → 全 PASS
- [ ] **Step 5:** Commit `[feat] [頒獎秀] 新增活動檔API、上傳與指令通道`

### Task 3: 瀏覽器控制 + 進入點 + 瀏覽器測試輔助

**Files:**
- Create: `app/browser.py`, `server.py`, `start.bat`, `tests/chrome.py`
- Test: `tests/test_browser.py`

**Interfaces:**
- Consumes: `make_server`, `App`(Task 2)
- Produces:
  - `app/browser.py`: `monitors() -> list[tuple[l,t,r,b,primary]]`(搬現行); `cdp_call(ws_url: str, method: str, params: dict|None=None) -> dict`(最小 websocket 客戶端, 搬桌面版 `server.py` 的 `cdp` 並改成吃 ws_url); `devtools_json(port, path) -> list|dict`; `open_stage(url) -> str`、`open_console(url) -> subprocess.Popen`(Global Constraints 的參數); `toggle_fullscreen() -> str`(找 url 含 `/stage/` 的 page → `Browser.getWindowForTarget` → 切 fullscreen/normal, 回傳狀態文字)
  - `server.py`: 建 server(`port=8791`)、`on_command` 處理 `fullscreen`/`openStage`、開控制台與投影; 主迴圈每秒檢查: 啟動 20 秒後, 若 `clients("console") == 0` 且 `time.time() - last_console_seen > 8` 則關閉伺服器結束; 埠被占用時用 tkinter messagebox 提示(同現行)後結束; `--no-browser` 參數跳過開視窗與自動結束(測試用)
  - `tests/chrome.py`: `class Headless` context manager: 開 headless Chrome(`--headless=new --remote-debugging-port=<自由埠> --user-data-dir=<暫存> --autoplay-policy=no-user-gesture-required`), 方法 `open(url) -> None`、`eval(js: str, timeout=10) -> any`(`Runtime.evaluate` with `awaitPromise`, `returnByValue`)、`console_errors() -> list[str]`(開頁時啟用 `Runtime.enable` 收 `exceptionThrown` 與 console error)、`wait(js_cond, timeout) -> bool`

- [ ] **Step 1: 寫失敗測試** `tests/test_browser.py::test_headless_eval`: 起 Task 2 伺服器(暫存根, 放 `console/index.html` = `<title>ok</title>`), `Headless().open(.../console/)`, `eval("document.title") == "ok"`, `console_errors() == []`
- [ ] **Step 2:** Run `python -m unittest tests.test_browser -v` → FAIL
- [ ] **Step 3:** 實作 `app/browser.py`、`tests/chrome.py`、`server.py`、`start.bat`
- [ ] **Step 4:** Run `python -m unittest discover tests -v` → 全 PASS; 手動 `python server.py --no-browser` 後 `curl http://127.0.0.1:8791/api/state` 回 JSON
- [ ] **Step 5:** Commit `[feat] [頒獎秀] 新增瀏覽器控制、伺服器進入點與瀏覽器測試輔助`

### Task 4: 共用工具包 kit + 動畫接口文件

**Files:**
- Create: `kit/award-kit.js`, `kit/award-kit.css`, `kit/audio/**`, `kit/demo/**`, `docs/ANIM_API.md`
- Test: `tests/test_kit.py`, 暫時測試動畫 `tests/fixtures/anims/probe/`(`index.html` + `anim.json`)

**Interfaces:**
- Produces(`window.AwardKit`):
  - `AwardKit.run(play)`: `play(stage: HTMLElement, data, kit) -> void`; 載入後建 16:9 舞台(同現行 `#stage` CSS), 預載 kit 與動畫的 `audio/sound.json`; 在 iframe 中: 對 parent 發 `{type:'ready'}`, 收 `play` 後呼叫 `play(...)`; 不在 iframe(`window.parent === window`)中: 用 demo 資料自動播, 右下角顯示 [重播] 與成就數輸入(0~15)
  - `data`: `{team, teamImg, achievements:[{name, card}], allAchievements:[...], total, vol, muted}`
  - `kit.cue(ms, name, opts={rate, vol, dur})`: 先找動畫 `audio/sound.json`, 再找 `kit/audio/sound.json`; 格式同現行(`sfx`/`music`, `vol`, `offset`, `loop`)
  - `kit.music(name)`: 播動畫或 kit 的 music 條目(淡入 1.2 秒, 循環)
  - `kit.card(parent, ach) -> HTMLElement`: `div.ach-card`(正方形, `aspect-ratio:1`, 寬度由呼叫方以 em 設定)內含 `<img>` `object-fit:contain`; `card` 為 null 時顯示名稱文字方塊
  - `kit.art(parent) -> HTMLElement`: 形象圖或隊名卡(同現行 `D.art`)
  - `kit.layout(n, box:[x0,y0,x1,y1], w, h, maxCols=5, maxScale=1) -> {sc, p:[[x,y],...]}`: 現行 `fit`, n=0 回 `{sc:1,p:[]}`, 支援 n>10
  - `kit.A(el, keyframes, opts)`, `kit.h(parent, cls, text)`, `kit.at(el,x,y)`, `kit.inn/out/popIn/fitW/stars/burst/stp`: 搬現行同名工具
  - `kit.ended(ms)`: ms 後對 parent 發 `{type:'ended'}`(demo 模式改顯示「結束」字樣)
  - 處理 parent 的 `setvol`/`mute` 訊息
  - demo 模式網址參數: `?n=<0..15>`(成就數, 預設 4)、`?speed=<k>`(時間軸加速, `A()` 的 delay/duration 與 `cue`/`ended` 的 ms 都除以 k, 測試用); 播完設 `AwardKit.done = true`
  - `AwardKit.audio`: 不經 `run` 也能用的音效物件 `{init(soundJsonUrls: string[]) -> Promise, cue(ms,name,opts), music(name), setVol(v), mute(on), stopAll()}`, 給投影外殼用
- `kit/audio/`: 從桌面 `web/audio` 複製 `sfx/{start,name,unlock,unlock_01..10,finale}.ogg`、`music/standby.ogg`; `sound.json` 只含這些; `credits.md` 只列這些的來源
- `kit/demo/`: `team.png`(漸層 + 「示範隊伍」字樣, 800×450)與 `ach-1..10.png`(512×512, 不同顏色 + 「成就 N」), 由 Task 9 的 `tools/render_cards.html` 同一套方法產生, 本 task 先用 Python 寫最小 PNG(純色)占位亦可, Task 9 再覆蓋
- `docs/ANIM_API.md`: 資料夾結構、`anim.json` 欄位(`name`, `music`, `maxAch`)、訊息表、`kit` 函式表、卡片正方形規範、如何單獨開啟預覽、如何加入 credits

- [ ] **Step 1: 寫失敗測試** `tests/test_kit.py`(用 `Headless` + Task 2 伺服器, 專案根為 repo 本身, 另把 `tests/fixtures/anims/probe` 複製進暫存根的 `anims/`): probe 動畫的 play 會把 `data.achievements.length` 寫進 `window.__n`, 對每個成就 `kit.card` 一次, 然後 `kit.ended(100)`
  - `test_demo_mode`: 直接開 `/anims/probe/index.html` → `wait("window.__n===4")`(demo 預設 4 個)且 `document.querySelectorAll('.ach-card').length == 4`, `console_errors()==[]`
  - `test_iframe_protocol`: 開一個測試頁(fixture `tests/fixtures/host.html`, 建 iframe 指向 probe, 收到 ready 後送含 0 個成就的 play, 收到 ended 時設 `window.__ended=true`) → `wait("window.__ended")`
  - `test_layout_many`: 在 probe 頁 `eval("AwardKit._kit.layout(15,[0,0,100,100],10,10).p.length") == 15`
- [ ] **Step 2:** Run `python -m unittest tests.test_kit -v` → FAIL
- [ ] **Step 3:** 實作 kit、複製音檔、寫 ANIM_API.md
- [ ] **Step 4:** Run `python -m unittest discover tests -v` → 全 PASS
- [ ] **Step 5:** Commit `[feat] [頒獎秀] 新增動畫共用工具包與動畫接口文件`

### Task 5: 投影外殼 stage

**Files:**
- Create: `stage/index.html`
- Test: `tests/test_stage.py`

**Interfaces:**
- Consumes: SSE `role=stage`、`GET /api/state`、`GET /api/play/<gid>`(Task 2); 動畫訊息協定(Task 4)
- Produces: 指令處理 `{cmd:'play', g:<group_id>}`、`{cmd:'standby'}`、`{cmd:'mute', on}`、`{cmd:'setvol', v}`; 播放時 `iframe#anim`(`src=/anims/<anim>/index.html`)

- [ ] **Step 1: 寫失敗測試** `tests/test_stage.py`(伺服器專案根 = repo, events 指向暫存; 先用 API 建活動、2 成就、1 組 anim=`probe` 並把 probe fixture 放進暫存的 anims 根 —— `make_server` 若需要, 加 `anims_dir` 參數覆寫)
  - `test_standby_shows_title`: 開 `/stage/` → 畫面文字含活動標題, 有 2 個 `.ach-card`
  - `test_play_and_count`: POST `/api/cmd {cmd:'play', g:'g1'}` → `wait("document.querySelector('iframe#anim')")`; probe 回 ended 後 `wait` 出現 `.cnt` 文字 `解鎖 1 / 2`(組勾了 1 個)
  - `test_switch_removes_iframe`: 播放中送 `standby` → `iframe#anim` 不存在
- [ ] **Step 2:** Run → FAIL
- [ ] **Step 3:** 實作: 待機(標題、副標「成就頒獎即將開始」、所有成就卡片圖一排輕量浮動、`standby` 音樂, 用 kit 的音效系統以同頁 `<script src=/kit/award-kit.js>` 的非 run 模式 API `AwardKit.audio`)、播放(建 iframe、ready 後送 play、ended 後疊 `.cnt` 並 `cue('finale')`)、音量轉送、鍵盤: `1`~`9` 第 N 組、`→`/`PageDown`/空白 下一組、`R` 重播、`Esc`/`S` 待機、`M` 靜音; SSE 斷線時左下角「控制台未連線」
- [ ] **Step 4:** Run `python -m unittest discover tests -v` → 全 PASS
- [ ] **Step 5:** Commit `[feat] [頒獎秀] 新增投影頁外殼與動畫播放器`

### Task 6: 遷移拉霸機台 `anims/slot`

**Files:**
- Create: `anims/slot/{index.html, anim.json, audio/sound.json, audio/**, credits.md}`
- Test: `tests/test_anims.py`(本 task 建立, Task 7 只加參數)

**Interfaces:**
- Consumes: kit 全部(Task 4)
- Produces: `anim.json` = `{"name":"拉霸機台","music":"slot","maxAch":10}`(`music` 是 `audio/sound.json` 的 music key)

- [ ] **Step 1: 寫失敗測試** `tests/test_anims.py`: `ANIMS = ["slot"]`; 每套 × 成就數 `[0, 1, 3, 10, 15]`: 開 `/anims/<id>/index.html?n=<k>&speed=8`(demo 模式讀 `n` 決定成就數、`speed` 讓 `kit` 的時間軸加速: `A()` 的 delay/duration 與 `cue`/`ended` 的 ms 都除以 speed) → `wait("window.AwardKit.done", 20)` 且 `console_errors()==[]`, 且結束時 `.ach-card` 數量 == k
- [ ] **Step 2:** Run → FAIL(還沒有 slot)
- [ ] **Step 3:** 從桌面 `web/index.html` 的 `SLOT` + slot 相關 CSS 搬過來: 用 `kit` 的工具; 跳出的 `chip` 改成 `kit.card`(正方形, 排版 `kit.layout(n,[13,62,87,87],9.5,9.5,5,1.3)` 起調); 滾輪墊字用 `data.allAchievements` 的 name(不足時重複); 成就光暈色用動畫內色盤 `['#b6f23c','#3fd0f0','#ff4fc8','#ffd23f','#a07bff','#ff8a3d']` 依序; 音效 `slot_*`、`coin` 與 `music/slot.ogg` 複製進 `audio/`, `credits.md` 照桌面 `credits.md` 對應列
- [ ] **Step 4:** Run `python -m unittest tests.test_anims -v` → PASS; 用 Chrome 直接開 demo 目視一次正常節奏(`speed=1`)
- [ ] **Step 5:** Commit `[feat] [頒獎秀] [拉霸機台] 遷移拉霸機台動畫為獨立外掛`

### Task 7: 遷移 卡牌對決 / 夜空煙火 / 扭蛋機

**Files:**
- Create: `anims/cards/**`, `anims/fireworks/**`, `anims/gacha/**`(結構同 Task 6)
- Modify: `tests/test_anims.py`(`ANIMS` 加三套)

各套 `anim.json`: `{"name":"卡牌對決","music":"cards","maxAch":10}`、`{"name":"夜空煙火","music":"fireworks","maxAch":10}`、`{"name":"扭蛋機","music":"gacha","maxAch":10}`。

- [ ] **Step 1:** `ANIMS = ["slot","cards","fireworks","gacha"]`, Run → 3 套 FAIL
- [ ] **Step 2:** 搬 `CARDS`: 發出的直式牌 `.dcard` 改成正方形牌(寬高相同), 牌面 = `kit.card`; 邊框色用動畫色盤
- [ ] **Step 3:** 搬 `FIREWORKS`: 橫長 `card()` 改 `kit.card` 正方形, 排版 `w=h`; 爆炸色用色盤
- [ ] **Step 4:** 搬 `GACHA`: 扭蛋殼上半色用色盤, 開出的 `chip` 改 `kit.card`
- [ ] **Step 5:** 每套音效、音樂、`credits.md` 拆到各自 `audio/`
- [ ] **Step 6:** Run `python -m unittest tests.test_anims -v` → 全 PASS; 每套 demo 目視一次
- [ ] **Step 7:** Commit `[feat] [頒獎秀] 1.遷移卡牌對決動畫為獨立外掛 2.遷移夜空煙火動畫為獨立外掛 3.遷移扭蛋機動畫為獨立外掛`

### Task 8: 網頁控制台

**Files:**
- Create: `console/index.html`, `console/console.css`, `console/console.js`
- Test: `tests/test_console.py`

**Interfaces:**
- Consumes: Task 2 全部 API、`role=console` SSE

- [ ] **Step 1: 寫失敗測試** `tests/test_console.py`(Headless 開 `/console/`, 用 DOM 操作 + `eval`; 給關鍵元素固定 `data-test` 屬性: `new-event`, `event-select`, `title`, `add-group`, `group-card`, `group-name`, `group-anim`, `ach-check`, `play`, `tab-ach`, `add-ach`, `ach-row`, `ach-name`, `ach-delete`, `confirm-yes`, `status`)
  - `test_create_event_and_group`: 點 new-event 輸入「第三屆」確定 → `/api/state` current 為「第三屆」; add-group 兩次 → 等 1 秒(去抖動存檔)後 state.event.groups 長度 2
  - `test_add_ach_and_check`: 新增成就、改名「天籟之聲」、回組別分頁勾選 → state 中該組 `ach` 含其 id
  - `test_delete_ach_cascades`: 刪除該成就並 confirm-yes → 該組 `ach` 為空
  - `test_missing_anim_flagged`: 用 API 把組 anim 設 `"nope"` 後重載 → 該組 `group-anim` 有 class `bad`
  - `test_overflow_warning`: 某組勾的數量 > 其動畫 `maxAch` → 該組卡有 class `warn`
  - `test_play_sends_cmd`: 開一個 stage SSE 監聽, 點 play → 收到 `{cmd:'play', g:<id>}`
- [ ] **Step 2:** Run → FAIL
- [ ] **Step 3:** 實作控制台(版面照 spec 的示意圖):
  - 頂列: 活動下拉(切換 = `open`)、[開新](頁內小表單: 名稱 + 「從目前活動複製」勾選)、標題欄位
  - 分頁「組別」: 組卡(隊名、形象圖縮圖 + [選圖]、動畫下拉、成就勾選清單、數量、▶ 播放、刪除、左右移動), [+ 新增組別](預設名「第N組」、anim=第一套)
  - 分頁「成就列表」: 每列 縮圖 + [換圖] + 名稱 + 上下移動 + 刪除; [+ 新增成就]; 上傳提示「正方形圖, 建議 512×512 以上」; 非正方形的圖載入後標黃
  - 底列: [■ 待機] [↻ 重播] [🔇 靜音] 音量滑桿(0~1.5, 存進 event.vol 並送 setvol) [⛶ 切換全螢幕] [開啟投影網頁] + 狀態文字(投影連線數)
  - 任何修改 → 400ms 去抖動後 `POST /api/event/save`; 選圖 = `<input type=file>` → `POST /api/upload` → 寫回欄位再存
  - 刪除用頁內確認列(`confirm-yes`/取消), 不用瀏覽器對話框
- [ ] **Step 4:** Run `python -m unittest discover tests -v` → 全 PASS
- [ ] **Step 5:** Commit `[feat] [頒獎秀] [控制台] 新增網頁控制台`

### Task 9: 第二屆資料遷移 + 示範素材

**Files:**
- Create: `tools/render_cards.html`, `tools/migrate_v2.py`
- Modify: `kit/demo/*`(以正式渲染覆蓋占位圖)
- Test: `tests/test_migrate.py`

**Interfaces:**
- Consumes: `new_event/save_event/save_asset`(Task 1), `Headless`(Task 3)
- Produces: `python tools/migrate_v2.py <桌面 GameJamAward 路徑> [活動名=第二屆]` → `events/第二屆/`

- [ ] **Step 1: 寫失敗測試** `tests/test_migrate.py::test_migrate`: 用 fixture `settings.json`(4 組, 其中一組勾 5 項、一組勾 2 項, img 指向 fixture 圖)跑 `migrate(src_dir, events_root, "第二屆")` → event 有 10 個成就、每個 card 檔存在且為 512×512 PNG(讀 PNG IHDR); 勾 5 項那組 `ach` 長度 6 且含「這也太多了吧」的 id; 勾 2 項那組長度 2; 4 組 anim 依序 `slot, cards, fireworks, gacha`; 隊名與形象圖已複製
- [ ] **Step 2:** Run → FAIL
- [ ] **Step 3:** `tools/render_cards.html`: 收 `?name=&color=&icon=`(icon 為現行 `ICON` 的 key, SVG 字串從桌面 `index.html` 搬)畫 512×512 正方形卡(深底、顏色外框與光暈、上方大圖示、下方名稱自動縮字); `migrate_v2.py` 用 `Headless` 開該頁, `Page.captureScreenshot` (clip 512×512) 存 PNG; 10 成就的 name/color/icon 對照照桌面 `index.html` 的 `ALL`; `ach` 規則: 原勾選去掉 index 7 後若 ≥5 則加回 index 7
- [ ] **Step 4:** 同一渲染頁產生 `kit/demo/ach-1..10.png`(「成就 1」…, 不同色)與 `team.png`
- [ ] **Step 5:** Run `python -m unittest discover tests -v` → 全 PASS; 對桌面真實資料跑一次 `python tools/migrate_v2.py C:\Users\user\Desktop\GameJamAward`, 開控制台確認第二屆 4 組與現行一致
- [ ] **Step 6:** Commit `[feat] [頒獎秀] 1.新增第二屆資料遷移工具 2.更新示範素材為正方形卡片`(events/ 不進 commit)

### Task 10: README 與整體驗收

**Files:**
- Create: `README.md`
- Modify: `start.bat`(確認相對路徑)

- [ ] **Step 1:** README: 啟動方式(`start.bat`)、辦新活動流程(開新 → 成就列表 → 組別 → 播放)、卡片圖規範(正方形 512×512+)、加新動畫(連 `docs/ANIM_API.md`)、音樂署名全文(五首曲名 + Kevin MacLeod + CC BY 4.0 連結)、鍵盤快捷鍵
- [ ] **Step 2:** 全部測試 `python -m unittest discover tests -v` → 全 PASS
- [ ] **Step 3:** 實機: `start.bat` → 控制台在主螢幕、投影在延伸螢幕全螢幕; 第二屆 4 組各播一次; 切換全螢幕兩次; 關控制台視窗後 10 秒內伺服器結束(`Get-NetTCPConnection -LocalPort 8791` 無結果)
- [ ] **Step 4:** Commit `[docs] [頒獎秀] 新增使用說明`, push
