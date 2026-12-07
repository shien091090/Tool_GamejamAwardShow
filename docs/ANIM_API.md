# 動畫接口(ANIM_API)

每一套頒獎動畫都是一個獨立網頁(外掛), 投影頁外殼用 iframe 載入它、送資料給它、等它回報結束。所有動畫共用 `kit/award-kit.js`, 舞台、成就卡片、音效、排版、示範模式都由 kit 處理, 動畫只要寫「這一組怎麼演」。

## 資料夾結構

```
anims/
  <動畫id>/               資料夾名就是動畫 id(活動檔 groups[].anim 存的值)
    index.html            必要
    anim.json             必要
    audio/                選用: 這套動畫自己的音效
      sound.json
      sfx/*.ogg
      music/*.ogg
    credits.md            選用(有用到素材就要寫): 音樂/音效來源與授權
```

缺 `index.html` 或 `anim.json` 壞掉的資料夾, 控制台不會列出。

## `anim.json`

```json
{ "name": "拉霸機台", "music": "slot", "maxAch": 10 }
```

| 欄位 | 說明 |
|---|---|
| `name` | 控制台下拉選單顯示的名稱; 沒填時用資料夾名 |
| `music` | 選用。開始播放時 kit 自動播的背景音樂, 值是 `audio/sound.json` 裡 `music` 的 key(也可以是 kit 共用音效的 key) |
| `maxAch` | 建議的成就數上限(預設 10)。超過時控制台只會標黃提示, 不擋勾選, 播放時也不截斷, 所以動畫必須能排任意數量(用 `kit.layout`) |

## `index.html` 最小範例

```html
<!DOCTYPE html>
<html lang="zh-Hant">
<head><meta charset="utf-8"><title>我的動畫</title>
<style>
  /* 這套動畫自己的樣式; 共用樣式(舞台、.sc、.c、.ach-card…)由 kit 自動載入 */
  .sc.bg-mine{background:linear-gradient(#123,#456)}
</style>
</head>
<body>
<script src="../../kit/award-kit.js"></script>
<script>
AwardKit.run((stage, data, kit) => {
  stage.classList.add('bg-mine');
  kit.cue(0, 'start');
  const art = kit.at(kit.h(stage, 'c'), 50, 45);
  art.style.cssText += 'width:24em;height:13.5em';
  kit.art(art);
  kit.inn(art, 200, 600);
  kit.cue(400, 'name');

  const n = data.achievements.length;
  const L = kit.layout(n, [5, 10, 95, 95], 6, 6);   // 每格 6em 見方
  const sp = kit.stp(500, n);
  data.achievements.forEach((a, i) => {
    const c = kit.card(stage, a);
    c.classList.add('c');
    c.style.width = '6em';
    kit.popIn(c, L.p[i][0], L.p[i][1], 3000 + i * sp, null, L.sc);
    kit.cue(3000 + i * sp, 'unlock', {rate: 2 ** (Math.min(i, 9) / 12)});
  });
  kit.ended(3000 + n * sp + 300);
});
</script>
</body>
</html>
```

- 範例的背景選擇器寫成 `.sc.bg-mine` 而不是 `.bg-mine`: kit 樣式已經替 `.sc` 設了背景, kit 樣式是在動畫自己的樣式之後才載入, 單一 class 權重相同時會被後載入的蓋掉, 寫成 `.sc.bg-mine` 權重較高才贏得過
- `play(stage, data, kit)` 會在每次播放時被呼叫一次; 重播時 kit 會先清空舞台、取消所有動畫與排程, 再呼叫一次
- `stage` 是 16:9 舞台裡的場景元素 `.sc`, 字級是 `4cqh`(舞台高度的 4%), **所有尺寸請用 `em` 或 `%`**, 投影解析度改變時才會等比例縮放
- `play` 必須是同步排好整條時間軸(用 `kit.A`、`kit.cue`、`kit.later`), 最後呼叫 `kit.ended(ms)`
- `play` 丟出例外時 kit 會在 console 印錯誤並直接回報結束, 讓頒獎繼續

## `data`

```js
{
  team: '第1組',                       // 隊名
  teamImg: '/events/.../team-g1.png',  // 形象圖網址, 沒有時為 null
  achievements: [{name, card}],        // 這一組解鎖的成就(依成就列表順序), 可能是 0 個, 也可能超過 10 個
  allAchievements: [{name, card}],     // 活動的整份成就列表(拉霸滾輪墊字等用途)
  total: 10,                           // 成就總數
  vol: 0.8, muted: false               // 目前音量(kit 已自動套用, 動畫通常不用管)
}
```

`card` 是成就卡片圖網址, 可能為 `null`(還沒上傳圖)。成就沒有顏色欄位, 動畫需要光暈/爆炸顏色時用自己的色盤依序分配。

## 訊息(外殼 ↔ 動畫, `postMessage`, 同源)

| 方向 | 訊息 | 說明 |
|---|---|---|
| 動畫 → 外殼 | `{type:'ready'}` | kit 載完樣式與音效後自動送出 |
| 外殼 → 動畫 | `{type:'play', data}` | kit 收到後呼叫 `play(stage, data, kit)` |
| 外殼 → 動畫 | `{type:'setvol', vol}` | kit 自動處理(0~1.5) |
| 外殼 → 動畫 | `{type:'mute', on}` | kit 自動處理 |
| 動畫 → 外殼 | `{type:'key', key, repeat, ctrlKey, metaKey, altKey}` | kit 自動轉送 iframe 內的按鍵, 讓外殼快捷鍵在焦點落入 iframe 時仍有效 |
| 動畫 → 外殼 | `{type:'ended'}` | `kit.ended(ms)` 到時送出; 外殼接手疊「解鎖 n / 總數」與終場音效 |

訊息全部由 kit 處理, 動畫不需要自己寫 `postMessage`。**終場音效 `finale` 與計數由外殼負責, 動畫不要自己播。**

## `kit` 函式表

### 時間軸規則

**所有跟時間有關的事一律用 kit 的工具排程**(`kit.A` 的 delay/duration、`kit.cue`、`kit.later`、`kit.ended`, 以及建立在它們上面的 `inn/out/popIn/burst`)。不要直接用 `setTimeout`、`setInterval`、`el.animate`、CSS `animation`/`transition` 排時間軸, 原因:

1. 重播或換組時, kit 只清得掉自己排的東西
2. 網址參數 `?speed=k` 會把 kit 排的所有時間除以 k(自動測試用 `speed=8` 快轉), 自己排的時間不會跟著快轉, 測試就會失敗或對不上

### 工具

| 函式 | 說明 |
|---|---|
| `kit.A(el, keyframes, opts)` | `el.animate` 包裝; 預設 `{duration:600, fill:'both', easing:kit.EZ}`, delay/duration/endDelay 依 speed 縮放 |
| `kit.h(parent, cls, text)` | 建一個 `div`(可給 class 與文字)並加進 parent, 回傳元素 |
| `kit.C(s)` | `'translate(-50%,-50%) ' + s`, 配合 `.c`(以中心點定位)的 transform |
| `kit.at(el, x, y)` | 設 `left:x%; top:y%`, 回傳 el |
| `kit.inn(el, t, d=400)` / `kit.out(el, t, d=400)` | 在 t 毫秒淡入 / 淡出 |
| `kit.popIn(el, x, y, t, from, sc=1)` | 從 `from:[x,y]`(或原地)彈出到 (x,y), 最終縮放 sc |
| `kit.burst(stage, x, y, color, t, n=18, r=6)` | 在 (x,y) 炸出 n 顆火花, 半徑 r em |
| `kit.stars(parent, n)` | 灑 n 顆固定位置的星點(`.dust`) |
| `kit.fitW(el, maxPx)` | 元素寬度超過 maxPx 時縮小字級(長隊名用) |
| `kit.stp(base, n)` | 成就間隔: n≤5 用 base, 越多越短(最短 base×0.55) |
| `kit.layout(n, [x0,y0,x1,y1], w, h, maxCols=5, maxScale=1)` | 在框內(百分比座標)排 n 個 w×h(em)的格子, 回傳 `{sc, p:[[x,y],…]}`: `sc` 是縮放倍率, `p` 是各格中心點。n=0 回 `{sc:1, p:[]}`, n 很大時自動縮小 |
| `kit.card(parent, ach)` | 產生成就卡片 `div.ach-card`(見下節), 回傳元素 |
| `kit.art(parent)` | 形象圖 `<img>`(contain); 沒圖時是漸層底的隊名卡 `.noart` |
| `kit.cue(ms, name, opts)` | ms 後播音效 `name`; `opts = {rate, vol, dur, variant}`: `rate` 播放速度(變調), `vol` 音量倍率, `dur` 循環播放的毫秒數, `variant` 選 `variants` 裡第幾個檔 |
| `kit.music(name)` | 換背景音樂(淡入 1.2 秒、循環, 舊的淡出)。通常用 `anim.json` 的 `music` 自動播就好 |
| `kit.later(ms, fn)` | ms 後執行 fn(需要在時間軸上做 JS 動作時用) |
| `kit.ended(ms)` | ms 後回報主動畫結束 |
| `kit.EZ` / `kit.POP` | 常用 easing: 平順減速 / 彈跳 |

kit 共用樣式提供的 class: `.c`(中心定位)、`.noart`、`.spark`、`.rocket`、`.dust`、`.flash`、`.ach-card`; CSS 變數 `--gold --teal --coral --cream --deep --mute`。

## 成就卡片圖(正方形規範)

- 一個成就 = 一張圖, 系統不疊文字也不加框; 外觀完全由圖決定
- **卡片一律是正方形 1:1**, 建議 512×512 以上。非正方形的圖仍會以 `object-fit: contain` 置中顯示(控制台會標黃提示)
- `kit.card(parent, ach)` 產生 `div.ach-card`: `aspect-ratio:1`, 預設寬 `5em`, **由動畫設定 `style.width`(用 em)決定大小**、自己決定位置(通常加 `.c` 再用 `kit.at`/`kit.popIn`)
- 卡片圖為 `null` 或載入失敗時, 卡片內改顯示成就名稱方塊(`.ach-name`)
- 動畫的成就格子一律設計成正方形; 需要純文字(例如滾輪上的字)時用 `ach.name`

## 音效: `audio/sound.json`

格式與現行相同, 檔案路徑相對於 `sound.json`:

```json
{
  "music": { "slot": { "file": "music/slot.ogg", "vol": 0.4, "start": 0 } },
  "sfx": {
    "slot_spin": { "file": "sfx/slot_spin.ogg", "vol": 0.45, "offset": 0, "loop": true },
    "coin":      { "file": "sfx/coin.ogg", "vol": 0.64 }
  }
}
```

| 欄位 | 說明 |
|---|---|
| `file` | 音檔路徑(建議 `.ogg`) |
| `vol` | 基本音量, `cue` 的 `opts.vol` 會再乘上去 |
| `offset` | (sfx)從第幾秒開始播 |
| `loop` | (sfx)`true` 時循環到換組/重播為止; 一般用 `cue` 的 `dur` 指定循環長度即可 |
| `start` | (music)循環起點秒數 |
| `variants` | (sfx)替代檔案清單, 用 `cue(ms, name, {variant: i})` 選 |

查找順序: **先找動畫自己的 `audio/sound.json`, 找不到再找 `kit/audio/sound.json`**。同名時動畫自己的優先, 可以用來覆蓋共用音效。

kit 共用音效(`kit/audio/`): sfx `start`(開場)、`name`(隊名出現)、`unlock`(成就解鎖, 含 `variants` 10 個音高)、`finale`(終場, 外殼播)、music `standby`(待機, 外殼播)。

音檔缺漏、`sound.json` 不存在或無法解碼都不會中斷動畫, 只會在 console 出 warning、該音效不出聲。

## 單獨開啟預覽(示範模式)

伺服器開著時, 直接用瀏覽器開 `http://127.0.0.1:<埠>/anims/<動畫id>/index.html`。不在 iframe 裡時 kit 會:

- 用 `kit/demo/` 的示範資料(「示範隊伍」+ 示範卡片圖)自動播放
- 右下角顯示「成就數」輸入框(0~15)與 [重播] 按鈕; 改數字後按重播或 Enter
- 播完在畫面下方顯示「結束(解鎖 n / 總數)」並播終場音效, 同時設 `AwardKit.done = true`

網址參數:

| 參數 | 說明 |
|---|---|
| `?n=<0..15>` | 成就數, 預設 4; 超過 10 個時示範卡片圖循環使用 |
| `?speed=<k>` | 時間軸加速 k 倍(測試用) |
| `?img=0` | 示範資料不帶任何圖片, 檢查沒圖時的隊名卡與成就名稱方塊 |

## 加入 credits

用到任何外部音樂、音效或圖片素材, 在動畫資料夾放 `credits.md`, 格式比照 `kit/audio/credits.md`:

- 分「需要署名」與「不需署名」兩段; CC-BY 素材附上可直接貼到片尾的署名文字
- 表格列出每個檔案(或音效 key)、原始素材名稱與來源頁面
- 只列這套動畫資料夾裡實際用到的檔案; 共用音效的來源已寫在 `kit/audio/credits.md`

## 投影外殼用的 `AwardKit.audio`

不呼叫 `run` 也能用的音效物件(外殼的待機音樂與終場音效用它):

| 函式 | 說明 |
|---|---|
| `init(soundJsonUrls)` | 載入並解碼多個 `sound.json`(陣列順序 = 查找優先順序), 回傳 Promise, 失敗也不 reject |
| `cue(ms, name, opts)` | 同 `kit.cue` |
| `music(name)` | 同 `kit.music`; 還沒載完時會在載完後補播 |
| `setVol(v)` | 主音量 0~1.5 |
| `mute(on)` | 靜音開關(不給參數則切換) |
| `stopAll()` | 取消排程中的音效、停止循環音效、背景音樂淡出 |
