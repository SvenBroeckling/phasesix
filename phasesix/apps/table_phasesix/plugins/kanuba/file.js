// Finds out what a picture is without loading all of it.
const MOST = 4e6;  // the list of the files is near the beginning

/**
 * "map" for a map file from Kanuba, "gm" for the file with the topics of the game master, null for
 * other pictures. The file is read from the start, as not every server can send parts of it.
 */
export async function kindOf(address) {
  const stop = new AbortController(), r = await fetch(address, { signal: stop.signal });
  if (!r.ok) throw new Error(r.status === 404 ? "no-file" : "http-" + r.status);
  const reader = r.body.getReader();
  let have = new Uint8Array(0);

  // False if the file ends before
  async function upTo(size) {
    if (size > MOST) return false;
    const parts = [have];
    let length = have.length;
    while (length < size) {
      const { done, value } = await reader.read();
      if (done) break;
      parts.push(value);
      length += value.length;
    }
    if (parts.length > 1) {
      have = new Uint8Array(length);
      let at = 0;
      for (const p of parts) { have.set(p, at); at += p.length; }
    }
    return length >= size;
  }

  const text = at => String.fromCharCode(...have.subarray(at, at + 4));
  try {
    if (!await upTo(12) || text(0) !== "RIFF" || text(8) !== "WEBP") return null;
    for (let at = 12; await upTo(at + 8);) {
      const size = new DataView(have.buffer, have.byteOffset).getUint32(at + 4, true);
      if (text(at) === "KNBI") {
        if (!await upTo(at + 8 + size)) return null;
        const list = JSON.parse(await new Response(new Blob([have.subarray(at + 8, at + 8 + size)]).stream().pipeThrough(new DecompressionStream("deflate"))).text());
        if (list.format !== 1) throw new Error("newer-map");
        // Only the map itself has tiles outside of the folders for topics.
        return Object.keys(list.files).some(name => /^\d+\//.test(name)) ? "map" : "gm";
      }
      at += 8 + size + size % 2;
    }
    return null;
  } finally { stop.abort(); }
}
