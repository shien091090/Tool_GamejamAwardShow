# Game Jam 頒獎秀

## 這是什麼

一套給 Game Jam 頒獎典禮用的工具: 主螢幕開「控制台」編輯活動、按播放, 延伸螢幕全螢幕顯示「投影網頁」播放頒獎動畫。

- 伺服器: 純 Python 標準庫(`server.py`), 不需安裝任何套件
- 控制台(`console/`): 管理活動、組別、成就列表與圖片, 按播放
- 投影網頁(`stage/`): 待機畫面 + 以 iframe 載入動畫外掛 + 解鎖計數
- 動畫外掛(`anims/`): 拉霸機台、卡牌對決、夜空煙火、扭蛋機, 可自行新增
- 活動資料(`events/<活動名>/`): `event.json` 與上傳的圖片

需求: Windows、Python 3(開發環境為 3.14)、Google Chrome(安裝在預設路徑)。

## 啟動

雙擊 `start.bat`(或在專案資料夾執行 `pythonw server.py`)。程式會:

1. 啟動伺服器(`http://127.0.0.1:8791`)
2. 在延伸螢幕開投影網頁並全螢幕(只有一個螢幕時開在主螢幕)
3. 在主螢幕開控制台視窗

關閉控制台視窗後, 伺服器約 8 秒後自動結束(啟動後 20 秒內不判斷)。控制台已經開著時再按 `start.bat` 會跳出提示。

開發時可用 `python server.py --no-browser` 只起伺服器、不開視窗, 也不會自動結束。

## 辦一場新活動

1. **開新活動**: 控制台左上按「＋ 開新活動」, 輸入名稱(例: 第三屆)後按「建立」。勾「從目前活動複製」可帶過組別、成就與圖片
2. **成就列表**: 切到「成就列表」分頁, 「＋ 新增成就」, 每個成就選一張卡片圖並填名稱(可上下移動排序)
3. **組別**: 切到「組別」分頁, 「＋ 新增組別」, 填隊名、選形象圖、選動畫、勾這組解鎖的成就
4. **播放**: 頒獎時按該組的「▶ 播放」, 投影網頁就會播放那一組的動畫; 播完會疊上「解鎖 n / 總數」與終場音效

修改會自動儲存(控制台頂端顯示儲存狀態)。標題欄是投影待機畫面顯示的標題。

## 卡片圖規範

- 一個成就 = 一張圖, 系統不疊文字也不加框, 外觀完全由圖決定
- **正方形(1:1), 建議 512×512 以上**
- 格式 png / jpg / webp / gif, 單檔上限 20MB
- 非正方形的圖仍會置中完整顯示, 但控制台會標黃提示
- 沒上傳圖的成就在動畫裡會以成就名稱方塊代替

## 投影操作與鍵盤快捷鍵

控制台下方工具列: 「■ 待機」「↻ 重播」「靜音」「音量」「⛶ 切換全螢幕」「開啟投影網頁」。投影網頁視窗被關掉時, 按「開啟投影網頁」重開。

投影網頁取得焦點時(包含焦點落在動畫內)可用鍵盤:

| 按鍵 | 功能 |
|---|---|
| `1`~`9` | 播放第 1~9 組 |
| `→`、`PageDown`、空白鍵 | 播放下一組 |
| `R` | 重播目前這組 |
| `S`、`Esc` | 回到待機畫面 |
| `M` | 靜音 / 取消靜音 |
| `F` | 切換全螢幕 |

## 新增動畫

每套動畫是 `anims/<動畫id>/` 底下的一個資料夾(`index.html` + `anim.json`, 可帶自己的音效), 放進去後重新整理控制台就會出現在動畫下拉選單。接口、`kit` 函式與音效格式見 [docs/ANIM_API.md](docs/ANIM_API.md)。

動畫可單獨預覽: 伺服器開著時用瀏覽器開 `http://127.0.0.1:8791/anims/<動畫id>/index.html`。

## 從舊版遷移第二屆資料

把舊版(桌面 `GameJamAward`)的第二屆資料轉成活動檔:

```
python tools/migrate_v2.py <舊版 GameJamAward 資料夾路徑> [活動名=第二屆] [--force]
python tools/migrate_v2.py --demo
```

- 活動名預設 `第二屆`; 該活動已存在時預設不覆蓋, 加 `--force` 才強制覆蓋
- `--demo` 重新產生 `kit/demo/` 的示範卡片圖(`ach-1..10.png`)與 `team.png`

## 測試

```
python -m unittest discover tests
```

## 音樂署名

本專案的背景音樂來自 Kevin MacLeod (incompetech.com), 授權 CC BY 4.0, **使用時必須署名**。片尾或簡報請貼:

```
"Wallpaper"
Kevin MacLeod (incompetech.com)
Licensed under Creative Commons: By Attribution 4.0 License
http://creativecommons.org/licenses/by/4.0/

"Ultralounge"
Kevin MacLeod (incompetech.com)
Licensed under Creative Commons: By Attribution 4.0 License
http://creativecommons.org/licenses/by/4.0/

"Investigations"
Kevin MacLeod (incompetech.com)
Licensed under Creative Commons: By Attribution 4.0 License
http://creativecommons.org/licenses/by/4.0/

"Beachfront Celebration"
Kevin MacLeod (incompetech.com)
Licensed under Creative Commons: By Attribution 4.0 License
http://creativecommons.org/licenses/by/4.0/

"Monkeys Spinning Monkeys"
Kevin MacLeod (incompetech.com)
Licensed under Creative Commons: By Attribution 4.0 License
http://creativecommons.org/licenses/by/4.0/
```

| 曲名 | 用途 | 檔案 |
|---|---|---|
| Wallpaper | 待機畫面 | `kit/audio/music/standby.ogg` |
| Ultralounge | 拉霸機台 | `anims/slot/audio/music/slot.ogg` |
| Investigations | 卡牌對決 | `anims/cards/audio/music/cards.ogg` |
| Beachfront Celebration | 夜空煙火 | `anims/fireworks/audio/music/fireworks.ogg` |
| Monkeys Spinning Monkeys | 扭蛋機 | `anims/gacha/audio/music/gacha.ogg` |

授權全文: <http://creativecommons.org/licenses/by/4.0/>

## 素材授權

所有音效素材為 CC0(Kenney、OpenGameArt、BigSoundBank), 不需署名, 已剪接、混音與音量標準化。各素材的原始名稱與來源頁面:

- 共用音效與待機音樂: [kit/audio/credits.md](kit/audio/credits.md)
- 拉霸機台: [anims/slot/credits.md](anims/slot/credits.md)
- 卡牌對決: [anims/cards/credits.md](anims/cards/credits.md)
- 夜空煙火: [anims/fireworks/credits.md](anims/fireworks/credits.md)
- 扭蛋機: [anims/gacha/credits.md](anims/gacha/credits.md)

自己新增動畫並使用外部素材時, 請在該動畫資料夾放 `credits.md`。
