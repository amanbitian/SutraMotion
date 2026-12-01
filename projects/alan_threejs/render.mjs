import { readFile } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { finished } from 'node:stream/promises';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';

const [, , ffmpeg, directory] = process.argv;
const root = new URL('./', import.meta.url);
const { beats, captions, totalFrames } = JSON.parse(await readFile(directory + '/timeline.json', 'utf8'));
const launch = process.env.ALAN_BROWSER
  ? { executablePath: process.env.ALAN_BROWSER }
  : { channel: 'chrome' };
const software = process.env.ALAN_SOFTWARE_GL === '1';
const browser = await chromium.launch({
  ...launch,
  args: software ? ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] : ['--enable-gpu']
});

try {
  const page = await browser.newPage();
  page.on('pageerror', (error) => console.error(error.message));
  await page.route('http://alan.test/**', async (route) => {
    const path = new URL(route.request().url()).pathname.slice(1);
    if (!/^(scene\.(html|js)|node_modules\/three\/build\/[\w.]+\.js)$/.test(path)) {
      await route.abort();
      return;
    }
    const file = fileURLToPath(new URL(path, root));
    if (!existsSync(file)) {
      await route.abort();
      return;
    }
    await route.fulfill({ path: file, contentType: path.endsWith('.html') ? 'text/html' : 'text/javascript' });
  });
  await page.goto('http://alan.test/scene.html?export');
  await page.waitForFunction(() => window.drawAlanFrames, { timeout: 10000 });
  const adapter = await page.evaluate(() => {
    const gl = document.createElement('canvas').getContext('webgl2');
    const info = gl?.getExtension('WEBGL_debug_renderer_info');
    return info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : 'unavailable';
  });
  console.log('WebGL renderer:', adapter);

  const encoder = spawn(ffmpeg, [
    '-hide_banner', '-loglevel', 'error', '-y', '-f', 'image2pipe', '-framerate', '30',
    '-vcodec', 'mjpeg', '-i', 'pipe:0', '-i', 'narration.wav', '-i', 'captions.srt',
    '-map', '0:v', '-map', '1:a', '-map', '2:s', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
    '-crf', '14', '-preset', 'slow', '-profile:v', 'high', '-level:v', '4.1', '-pix_fmt', 'yuv420p',
    '-af', 'loudnorm=I=-16:TP=-1.5:LRA=7', '-ar', '48000',
    '-c:a', 'aac', '-b:a', '160k', '-c:s', 'mov_text',
    '-metadata:s:s:0', 'language=eng', '-disposition:s:0', '0', '-movflags', '+faststart', 'final.mp4'
  ], { cwd: directory, stdio: ['pipe', 'inherit', 'inherit'] });
  const done = once(encoder, 'close');
  // Observe pipe errors immediately, including when FFmpeg exits during a batch.
  const inputDone = finished(encoder.stdin);
  inputDone.catch(() => {});
  done.catch(() => {});
  try {
    let beatIndex = 0;
    let captionIndex = 0;
    for (let first = 0; first < totalFrames; first += 12) {
      const batch = [];
      for (let frame = first; frame < Math.min(first + 12, totalFrames); frame++) {
        while (beatIndex + 1 < beats.length && frame >= beats[beatIndex + 1].firstFrame) beatIndex++;
        while (captions[captionIndex] && frame >= captions[captionIndex].end) captionIndex++;
        const beat = beats[beatIndex];
        const end = beats[beatIndex + 1]?.firstFrame ?? totalFrames;
        const elapsed = frame - beat.firstFrame;
        const caption = captions[captionIndex];
        batch.push([beat, elapsed / 30, elapsed / (end - beat.firstFrame), beatIndex, beats.length,
          caption && frame >= caption.start ? caption.text : '']);
      }
      const images = await page.evaluate((args) => window.drawAlanFrames(args), batch);
      for (const image of images) {
        if (!encoder.stdin.write(Buffer.from(image, 'base64'))) await once(encoder.stdin, 'drain');
      }
      if (first % 240 === 0) console.log(`Rendered ${Math.min(first + batch.length, totalFrames)}/${totalFrames} frames`);
    }
    encoder.stdin.end();
    await inputDone;
    const [code] = await done;
    if (code !== 0) throw new Error(`FFmpeg exited with code ${code}`);
  } finally {
    if (encoder.exitCode === null) encoder.kill();
  }
} finally {
  await browser.close();
}
