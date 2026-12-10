// Pure Node.js WASM KTX2 -> Raw RGBA8888 decoder using Three.js's bundled Basis Universal transcoder.
// Usage: node decode_ktx2.mjs <input.ktx2> <output.rgba> <meta.json>

import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const basisDir = path.join(__dirname, "node_modules", "three", "examples", "jsm", "libs", "basis");
const basisJsCode = fs.readFileSync(path.join(basisDir, "basis_transcoder.js"), "utf8");
const BASIS = new Function("require", "process", "__dirname", `${basisJsCode}\nreturn BASIS;`)(
  require,
  process,
  basisDir
);

const [inPath, outRgbaPath, outMetaPath] = process.argv.slice(2);
if (!inPath || !outRgbaPath || !outMetaPath) {
  console.error("Usage: node decode_ktx2.mjs <input.ktx2> <output.rgba> <meta.json>");
  process.exit(1);
}

const wasmBinary = fs.readFileSync(path.join(basisDir, "basis_transcoder.wasm"));
const Module = await BASIS({ wasmBinary });
Module.initializeBasis();

const data = new Uint8Array(fs.readFileSync(inPath));
const ktx2 = new Module.KTX2File(data);
if (!ktx2.isValid()) {
  console.error("Invalid KTX2 file:", inPath);
  ktx2.close();
  ktx2.delete();
  process.exit(1);
}

const width = ktx2.getWidth();
const height = ktx2.getHeight();
if (!ktx2.startTranscoding()) {
  console.error("startTranscoding failed:", inPath);
  ktx2.close();
  ktx2.delete();
  process.exit(1);
}

// TranscoderTextureFormat.cTFRGBA32 = 13
const cTFRGBA32 = 13;
const dstSize = ktx2.getImageTranscodedSizeInBytes(0, 0, 0, cTFRGBA32);
const dst = new Uint8Array(dstSize);
const ok = ktx2.transcodeImage(dst, 0, 0, 0, cTFRGBA32, 0, -1, -1);
ktx2.close();
ktx2.delete();

if (!ok) {
  console.error("transcodeImageWithFlags failed:", inPath);
  process.exit(1);
}

fs.writeFileSync(outRgbaPath, dst);
fs.writeFileSync(outMetaPath, JSON.stringify({ width, height }));
