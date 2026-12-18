// Hand tracking in a background worker: detection no longer blocks the thread that draws Zenith,
// so animations and the cursor stay at a steady 60 fps.
importScripts('/web/vendor/vision_bundle.js');
let hl = null;
const conf = { runningMode: 'VIDEO', numHands: 2, minHandDetectionConfidence: 0.6, minHandPresenceConfidence: 0.6,
  minTrackingConfidence: 0.5 };

async function init() {
  const fs = await Vision.FilesetResolver.forVisionTasks('/web/vendor');
  const base = { modelAssetPath: '/models/hand/hand_landmarker.task' };
  try {
    hl = await Vision.HandLandmarker.createFromOptions(fs, { baseOptions: { ...base, delegate: 'GPU' }, canvas: new OffscreenCanvas(1, 1), ...conf });
    postMessage({ type: 'ready', mode: 'GPU' });
  } catch (e) {
    hl = await Vision.HandLandmarker.createFromOptions(fs, { baseOptions: { ...base, delegate: 'CPU' }, ...conf });
    postMessage({ type: 'ready', mode: 'CPU', why: String(e && e.message) });
  }
}

onmessage = (e) => {
  const m = e.data;
  if (m.type !== 'frame') return;
  const t0 = performance.now();
  try {
    const r = hl.detectForVideo(m.bitmap, m.ts);
    postMessage({ type: 'result', hands: r.landmarks || [], ms: performance.now() - t0 });
  } catch (err) {
    postMessage({ type: 'result', hands: [], ms: 0, err: String(err && err.message) });
  } finally {
    m.bitmap.close();
  }
};

init().catch((e) => postMessage({ type: 'failed', why: String(e && e.message) }));
