// 备用方案：用 macOS 的 say 生成录音。现在页面用的是 Gemini 录音，见 tools/gen_speech.py。
// 加 --list 时只输出页面里所有要朗读的日语（JSON：编号 k、文本 t、假名读音 r），不录音。
// 用法：node tools/gen-audio.mjs "Kyoko (Premium)" [--force]
// 只生成缺少的文件；文本已不再使用的旧录音会被删除。
import {readFileSync, writeFileSync, existsSync, mkdirSync, mkdtempSync, copyFileSync, readdirSync, rmSync, unlinkSync} from 'node:fs';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import os from 'node:os';

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const voice = process.argv[2];
const force = process.argv.includes('--force');
const listOnly = voice === '--list';
if (!voice) { console.error('需要语音名，例如 "Kyoko (Premium)"。可用：say -v "?" | grep ja_JP'); process.exit(1); }

// 在一个假的浏览器环境里运行页面脚本，拿到 jpSayAll()
const html = readFileSync(path.join(root, 'index.html'), 'utf8');
const code = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]).join('\n');
const stub = () => new Proxy(function () {}, {
  get: (t, k) => k === Symbol.toPrimitive ? () => '' : k === 'length' ? 0 : stub(),
  set: () => true, apply: () => stub(), construct: () => stub(),
});
const win = {};
const fakeGlobals = {window: win, document: stub(), localStorage: {getItem: () => null, setItem() {}}, Audio: function () {}, SpeechSynthesisUtterance: function () {}};
new Function(...Object.keys(fakeGlobals), code)(...Object.values(fakeGlobals));
const items = win.jpSayAll();
const seen = new Map();
for (const {k, t} of items) {
  if (seen.has(k)) { console.error(`文件名冲突：「${seen.get(k)}」和「${t}」都是 ${k}`); process.exit(1); }
  seen.set(k, t);
}

if (listOnly) { writeFileSync(1, JSON.stringify(items)); process.exit(0); }

const dir = path.join(root, 'audio');
mkdirSync(dir, {recursive: true});
const run = promisify(execFile);
const todo = items.filter(({k}) => force || !existsSync(path.join(dir, k + '.m4a')));
const tmpDir = mkdtempSync(path.join(os.tmpdir(), 'jp-gen-'));
let made = 0, next = 0;
// 同时录 4 段；先写临时文件，成功后再放进 audio/，中断也不会留下半截录音
await Promise.all(Array.from({length: 4}, async () => {
  while (next < todo.length) {
    const {k, t} = todo[next++];
    const aiff = path.join(tmpDir, k + '.aiff'), m4a = path.join(tmpDir, k + '.m4a');
    await run('say', ['-v', voice, '-o', aiff, '--', t]);
    await run('afconvert', ['-f', 'm4af', '-d', 'aac', '-c', '1', '-b', '48000', aiff, m4a]);
    copyFileSync(m4a, path.join(dir, k + '.m4a'));
    unlinkSync(aiff); unlinkSync(m4a);
    made++;
    if (made % 25 === 0) console.log(`已生成 ${made} 段`);
  }
}));
rmSync(tmpDir, {recursive: true, force: true});
const keep = new Set(items.map(x => x.k + '.m4a'));
let removed = 0;
for (const f of readdirSync(dir)) if (f.endsWith('.m4a') && !keep.has(f)) { unlinkSync(path.join(dir, f)); removed++; }
writeFileSync(path.join(dir, 'list.js'),
  `window.JP_AUD_VOICE=${JSON.stringify(voice)};\nwindow.JP_AUD=new Set(${JSON.stringify(items.map(x => x.k))});\n`);
console.log(`共 ${items.length} 段，新生成 ${made}，删除旧的 ${removed}。语音：${voice}`);
