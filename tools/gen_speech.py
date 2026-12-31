#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用 Gemini 语音把页面里所有要朗读的日语录好，放进 audio/。

录音、切分和批量接口都直接用背单词项目（../japaneseDictionary）里的 tools/gen_speech.py，
模型和声音也一样：gemini-3.8-flash-tts，Kore。API key 也读那个项目的 tools/.gemini_key，
或者环境变量 GEMINI_API_KEY；key 不会写进这个仓库。

    python3 tools/gen_speech.py record              # 批量接口录缺的，录完自动检查；不写进 audio/
    python3 tools/gen_speech.py check               # 只检查：让 Gemini 听写录音，和假名读音对比
    python3 tools/gen_speech.py redo KEY[=文本] ...  # 单独重录几条，可以换一种写法（比如改成假名）
    python3 tools/gen_speech.py install             # 全部录好后放进 audio/，更新 list.js
                                                    # 加 --keep-kana：单个假名保留原来的录音

每条录音缓存在 tools/.speech_cache/（不进 git），重复运行只补缺的。
"""
import base64
import importlib.util
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB = Path(os.environ.get("JP_SPEECH_LIB", ROOT.parent / "japaneseDictionary" / "tools" / "gen_speech.py"))
MODEL, VOICE = "gemini-3.8-flash-tts", "Kore"
CHECK_MODEL = "gemini-3.8-flash"
CACHE = ROOT / "tools" / ".speech_cache" / f"{MODEL}-{VOICE}"
HEARD = CACHE / "heard.json"

spec = importlib.util.spec_from_file_location("speech_lib", LIB)
gs = importlib.util.module_from_spec(spec)
sys.modules["speech_lib"] = gs
spec.loader.exec_module(gs)
gs.QUOTA_LOG = CACHE / "last_quota_error.json"


def load() -> list:
    out = subprocess.run(["node", str(ROOT / "tools" / "gen-audio.mjs"), "--list"],
                         check=True, capture_output=True).stdout
    return [gs.Item(x["k"], "clip", x["t"], x["r"], x["t"][:12]) for x in json.loads(out)]


def groups(items: list) -> list[list]:
    """长短相近的放在一批，切分时才好按长度核对。"""
    out = []
    for lo, hi, size in ((1, 2, 10), (3, 5, 20), (6, 10, 15), (11, 99, 12)):
        part = [i for i in items if lo <= len(i.reading) <= hi]
        out += [part[k:k + size] for k in range(0, len(part), size)]
    return out


def path(key: str) -> Path:
    return CACHE / f"{key}.m4a"


def record(items: list, wait: float) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    gs.load_items = lambda *_: items
    busy = gs.pending_keys(CACHE)
    todo = [i for i in items if not path(i.key).exists() and i.key not in busy]
    batches = groups(todo)
    print(f"共 {len(items)} 段，要录 {len(todo)} 段，{len(batches)} 次请求；还有 {len(busy)} 段在等结果", flush=True)
    gs.run_batch_api(gs.api_key(), MODEL, VOICE, "kanji", CACHE, batches, wait)


ROWS = {v: r for r, vs in {
    "あ": "あかさたなはまやらわがざだばぱぁゃ", "い": "いきしちにひみりぎじぢびぴぃ", "う": "うくすつぬふむゆるぐずづぶぷぅゅ",
    "え": "えけせてねへめれげぜでべぺぇ", "う ": "おこそとのほもよろごぞどぼぽぉょ"}.items() for v in vs}


def norm(s: str) -> str:
    """去掉标点和写法差别：片假名变平假名，长音符换成元音，几点换成假名。"""
    s = unicodedata.normalize("NFKC", s)
    for a, b in (("11じ", "じゅういちじ"), ("7じ", "しちじ"), ("6じ", "ろくじ")):
        s = s.replace(a, b)
    s = "".join(chr(ord(c) - 96) if "ァ" <= c <= "ヶ" else c for c in s)
    s = re.sub(r"(.)ー", lambda m: m[1] + ROWS.get(m[1], "ー").strip(), s)
    return re.sub(r"[^ぁ-ゖー0-9一-鿿]", "", s)


def check(items: list) -> None:
    heard = json.loads(HEARD.read_text("utf-8")) if HEARD.exists() else {}
    todo = [i for i in items if path(i.key).exists()
            and heard.get(i.key, {}).get("at") != path(i.key).stat().st_mtime]
    # 打乱顺序，免得它顺着五十音或上下文猜
    random.Random(len(todo)).shuffle(todo)
    key = gs.api_key()

    def ask(batch: list) -> None:
        parts = [{"text": f"次に日本語の音声が{len(batch)}個あります。それぞれ、聞こえたとおりに全部ひらがなで書き取ってください。"
                          "漢字・カタカナ・数字は使わないこと。助詞は「は・へ・を」と書くこと。意味を推測して直さないこと。"
                          "音声と同じ順番の文字列の配列で答えてください。"}]
        for n, i in enumerate(batch, 1):
            parts += [{"text": f"{n}:"}, {"inlineData": {"mimeType": "audio/mp4",
                       "data": base64.b64encode(path(i.key).read_bytes()).decode()}}]
        body = {"contents": [{"parts": parts}], "generationConfig": {
            "temperature": 0, "responseMimeType": "application/json",
            "responseSchema": {"type": "ARRAY", "items": {"type": "STRING"}}}}
        for attempt in range(5):
            try:
                resp = gs.request("POST", f"models/{CHECK_MODEL}:generateContent", key, body)
                texts = json.loads("".join(p.get("text", "") for p in resp["candidates"][0]["content"]["parts"]))
                if len(texts) != len(batch):
                    raise ValueError("条数不对")
                for i, t in zip(batch, texts):
                    heard[i.key] = {"at": path(i.key).stat().st_mtime, "text": t}
                return
            except Exception as e:  # noqa: BLE001 - 重试，最后仍失败就留给下次
                detail = e.read().decode("utf-8", "replace")[:300] if hasattr(e, "read") else ""
                print(f"  听写重试：{e} {detail}", file=sys.stderr, flush=True)
                time.sleep(3 * 2 ** attempt)

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(ask, [todo[k:k + 10] for k in range(0, len(todo), 10)]))
    HEARD.write_text(json.dumps(heard, ensure_ascii=False, indent=0), "utf-8")
    bad = missing = 0
    for i in items:
        got = heard.get(i.key, {}).get("text")
        if got is None:
            missing += 1
        elif norm(got) != norm(i.reading):
            bad += 1
            print(f"{i.key}\t{i.text}\t应为 {i.reading}\t听到 {got}")
    print(f"检查 {len(items) - missing} 段，{bad} 段和读音不同，{missing} 段还没检查")


def redo(items: list, args: list[str]) -> None:
    by_key, key = {i.key: i for i in items}, gs.api_key()

    def one(a: str) -> None:
        k, _, text = a.partition("=")
        pcm, rate = gs.synthesize(key, MODEL, VOICE, text or by_key[k].text)
        gs.save_m4a(gs.trim_silence(pcm, rate), rate, path(k))
        print("重录", k, text or by_key[k].text, flush=True)

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, args))


def pcm_of(f: Path) -> tuple:
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "a.wav"
        subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16", str(f), str(wav)], check=True, capture_output=True)
        return gs.wav_data(wav.read_bytes())


def tidy(item) -> bool:
    """去掉切分时带进来的杂音：和正文隔着 0.35 秒以上静音、又很轻的一小截。没有的话不动文件。"""
    pcm, rate = pcm_of(path(item.key))
    a, step = memoryview(pcm).cast("h"), rate // 100
    level = [max(abs(x) for x in a[i:i + step]) for i in range(0, len(a) - step + 1, step)]
    top, runs = max(level), []          # runs：有声音的段落 [开始, 结束, 最大音量]
    for n, v in enumerate(level):
        if v > 200:
            if runs and n - runs[-1][1] < 35:
                runs[-1][1:] = [n, max(runs[-1][2], v)]
            else:
                runs.append([n, n, v])
    kept = list(runs)
    while len(kept) > 1 and kept[0][2] < top * 0.08:
        kept.pop(0)
    while len(kept) > 1 and kept[-1][2] < top * 0.08:
        kept.pop()
    if kept == runs:
        return False
    start, end = max(kept[0][0] - 8, 0) * step, min((kept[-1][1] + 9) * step, len(a))
    gs.save_m4a(bytes(a[start:end]), rate, path(item.key))
    return True


def install(items: list, keep_kana: bool) -> None:
    """keep_kana：单个假名和拗音不换，保留 audio/ 里原来的录音。"""
    every = items
    if keep_kana:
        items = [i for i in items if not re.fullmatch("[ぁ-ゖァ-ヶ][ゃゅょャュョ]?", i.text)]
    lost = [i.text for i in items if not path(i.key).exists()]
    if lost:
        sys.exit(f"还有 {len(lost)} 段没录好：{lost[:10]}")
    with ThreadPoolExecutor(4) as pool:
        print(f"清掉 {sum(pool.map(tidy, items))} 段录音前后的杂音")
    out = ROOT / "audio"
    lost = [i.text for i in every if i not in items and not (out / f"{i.key}.m4a").exists()]
    if lost:
        sys.exit(f"audio/ 里没有这些假名的录音：{lost}")
    keep = {i.key + ".m4a" for i in every}
    for i in items:
        shutil.copyfile(path(i.key), out / f"{i.key}.m4a")
    old = [f for f in out.glob("*.m4a") if f.name not in keep]
    for f in old:
        f.unlink()
    # 版本号加在录音地址后面，手机不会继续播放缓存里的旧录音
    (out / "list.js").write_text(
        f"window.JP_AUD_VOICE={json.dumps('Google Gemini · ' + VOICE + ('，单个假名是 Kyoko' if keep_kana else ''), ensure_ascii=False)};\n"
        f"window.JP_AUD_VER={json.dumps(time.strftime('%y%m%d%H%M'))};\n"
        f"window.JP_AUD=new Set({json.dumps([i.key for i in every], separators=(',', ':'))});\n", "utf-8")
    print(f"放好 {len(items)} 段，保留原录音 {len(every) - len(items)} 段，删除不再使用的 {len(old)} 段")


def main() -> None:
    cmd, *args = sys.argv[1:] or [""]
    items = load()
    if cmd == "record":
        record(items, float(args[0]) if args else 1)
    elif cmd == "check":
        check(items)
    elif cmd == "redo" and args:
        redo(items, args)
    elif cmd == "install":
        install(items, "--keep-kana" in args)
    else:
        sys.exit(__doc__)
    if cmd in ("record", "redo"):
        print(f"token：输入 {gs.usage['input']}，输出 {gs.usage['output']}")


if __name__ == "__main__":
    main()
