// The .glb files in a .zip, read in the page (lively.md, 109): a whole pack of models brought in at once, each
// then going the way one file chosen by itself goes. Only what a zip of models needs: files stored or deflated,
// no encryption, no zip64. Anything else in the zip is passed over.

const EOCD = 0x06054b50; // end of central directory
const CENTRAL = 0x02014b50;
const LOCAL = 0x04034b50;
const MOST = 400; // models taken from one zip

async function inflate(bytes) {
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

// ``wanted(name)``: whether a file in the zip is one to take (by default, a .glb). Returns File objects, named by
// the last part of their path inside the zip. Throws an Error with ``message`` for a file that is not a zip.
export async function filesInZip(zip, wanted = (name) => /\.glb$/i.test(name)) {
  const buf = new Uint8Array(await zip.arrayBuffer());
  const view = new DataView(buf.buffer);
  let end = -1;
  for (let i = buf.length - 22; i >= Math.max(0, buf.length - 22 - 65535); i--) {
    if (view.getUint32(i, true) === EOCD) { end = i; break; }
  }
  if (end < 0) throw new Error("not a zip");
  const count = view.getUint16(end + 10, true);
  let at = view.getUint32(end + 16, true);
  const out = [];
  const decoder = new TextDecoder();
  for (let n = 0; n < count && out.length < MOST; n++) {
    if (view.getUint32(at, true) !== CENTRAL) throw new Error("not a zip");
    const flags = view.getUint16(at + 8, true);
    const method = view.getUint16(at + 10, true);
    const packed = view.getUint32(at + 20, true);
    const nameLen = view.getUint16(at + 28, true);
    const extraLen = view.getUint16(at + 30, true);
    const noteLen = view.getUint16(at + 32, true);
    const local = view.getUint32(at + 42, true);
    const path = decoder.decode(buf.subarray(at + 46, at + 46 + nameLen));
    at += 46 + nameLen + extraLen + noteLen;
    const name = path.split(/[\\/]/).pop();
    if (!name || path.endsWith("/") || path.startsWith("__MACOSX/") || name.startsWith("._") || !wanted(name)) continue;
    if (flags & 1 || (method !== 0 && method !== 8)) continue; // encrypted, or packed some other way
    if (view.getUint32(local, true) !== LOCAL) continue;
    const start = local + 30 + view.getUint16(local + 26, true) + view.getUint16(local + 28, true);
    const data = buf.subarray(start, start + packed);
    const bytes = method === 0 ? data : await inflate(data);
    out.push(new File([bytes], name, { type: "model/gltf-binary" }));
  }
  return out;
}

// What was chosen in a file picker, with every .zip opened into the models in it.
export async function withZipsOpened(files, wanted) {
  const out = [];
  for (const f of files) {
    if (/\.zip$/i.test(f.name)) out.push(...await filesInZip(f, wanted));
    else out.push(f);
  }
  return out;
}
