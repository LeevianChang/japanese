# 日语学习

手机上用的日语学习和刷题网页，内容取自第一～三课课件。在线地址：https://leevianchang.github.io/japanese/

**学习模式**
- 平假名、片假名、浊音·拗音：五十音表，点字听发音
- 第一课单词：按五十音单词、促音、长音、重音分组的单词卡
- 第二课打招呼：用语、意思和使用场景
- 第三课基础语法：8 个语法点的规则、表格和可以点着听的例句
- N5 其他语法：⑨–⑰ 共 9 组，覆盖数量词、动词变形、请求、比较等考点
- 语法考点一览：118 个考点，点一下跳到对应讲解

**刷题模式**
- 每题四选一，答完立即给出对错和讲解
- 平假名、片假名可以按行练习
- 语法 216 题：填空、选句子、选意思、选回答，可以按 17 组分开练
- 答错的题自动收进错题本，错题本保存在本机浏览器里

在 iPhone 上用 Safari 打开，点「分享 → 添加到主屏幕」，就能像 App 一样从桌面图标打开。

整个网页是一个 `index.html`，加上图标和 `manifest.json`，不需要构建。

## 发音录音

`audio/` 里的录音是 Google Gemini 语音（`gemini-3.8-flash-tts`，声音 Kore）事先录好的，页面直接播放；单个假名和拗音（104 段）目前还是 macOS 的 Kyoko。缺录音的句子才用设备自带语音。改了题目或例句后要补录：

```bash
python3 tools/gen_speech.py record    # 批量接口录缺的
python3 tools/gen_speech.py check     # 让 Gemini 听写录音，列出和假名读音不同的
python3 tools/gen_speech.py install   # 放进 audio/，更新 list.js；加 --keep-kana 保留单个假名的旧录音
```

脚本借用背单词项目 `../japaneseDictionary/tools/gen_speech.py` 里的录音代码和那边的 API key，key 不在这个仓库里。只依赖 Python 标准库、Node 和 macOS 自带的 `afconvert`。
