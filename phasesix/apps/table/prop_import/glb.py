"""Binary glTF (.glb): validation, the model's size and packing a glTF into one file.

The table loads a prop's model by one URL, so every model is stored as a
self-contained .glb: no external buffers or images. Multi-file glTF (Poly
Haven, Sketchfab archives) is packed here without extra dependencies.
"""

import base64
import json
import math
import posixpath
import struct
from urllib.parse import unquote

from django.utils.translation import gettext as _

MAGIC = b"glTF"
JSON_CHUNK = 0x4E4F534A
BIN_CHUNK = 0x004E4942
IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ktx2": "image/ktx2",
}
# A sane prop is between a coin and a house, in metres.
MIN_SIZE = 0.05
MAX_SIZE = 20.0


class GlbError(ValueError):
    """Not a usable model; the message is for the admin."""


def parse(data):
    """``(gltf, bin)`` of a .glb, checked to be self-contained glTF 2.0."""
    if len(data) < 20 or data[:4] != MAGIC:
        raise GlbError(_("This is not a .glb file."))
    version, length = struct.unpack_from("<II", data, 4)
    if version != 2:
        raise GlbError(_("Only glTF 2.0 models are supported."))
    if length != len(data):
        raise GlbError(_("The .glb file is truncated."))
    gltf, binary, offset = None, b"", 12
    while offset < length:
        if offset + 8 > length:
            raise GlbError(_("The .glb file is truncated."))
        chunk_length, chunk_type = struct.unpack_from("<II", data, offset)
        chunk = data[offset + 8 : offset + 8 + chunk_length]
        if len(chunk) != chunk_length:
            raise GlbError(_("The .glb file is truncated."))
        if gltf is None:
            if chunk_type != JSON_CHUNK:
                raise GlbError(_("The .glb file has no JSON chunk."))
            try:
                gltf = json.loads(chunk.decode("utf-8"))
            except (UnicodeDecodeError, ValueError, RecursionError):
                raise GlbError(_("The .glb file has broken JSON.")) from None
        elif chunk_type == BIN_CHUNK and not binary:
            binary = chunk
        # Chunk lengths include their padding to 4 bytes.
        offset += 8 + chunk_length
    if not isinstance(gltf, dict) or not str(
        gltf.get("asset", {}).get("version", "")
    ).startswith("2"):
        raise GlbError(_("Only glTF 2.0 models are supported."))
    for kind in ("buffers", "images"):
        for item in gltf.get(kind, []):
            uri = item.get("uri") if isinstance(item, dict) else None
            if uri is not None and not str(uri).startswith("data:"):
                raise GlbError(
                    _(
                        "The model refers to external files; upload a self-contained .glb."
                    )
                )
    if not gltf.get("meshes"):
        raise GlbError(_("The model contains no mesh."))
    return gltf, binary


def validate(data):
    parse(data)
    return data


# ---- size ---------------------------------------------------------------------------------


def _multiply(a, b):
    """4×4 column-major matrices, as glTF stores them."""
    return [
        sum(a[k * 4 + row] * b[col * 4 + k] for k in range(4))
        for col in range(4)
        for row in range(4)
    ]


def _node_matrix(node):
    if "matrix" in node:
        return [float(v) for v in node["matrix"]]
    tx, ty, tz = node.get("translation", (0, 0, 0))
    qx, qy, qz, qw = node.get("rotation", (0, 0, 0, 1))
    sx, sy, sz = node.get("scale", (1, 1, 1))
    rotation = [
        1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy + qz * qw), 2 * (qx * qz - qy * qw), 0,
        2 * (qx * qy - qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz + qx * qw), 0,
        2 * (qx * qz + qy * qw), 2 * (qy * qz - qx * qw), 1 - 2 * (qx * qx + qy * qy), 0,
        0, 0, 0, 1,
    ]  # fmt: skip
    scale = [sx, 0, 0, 0, 0, sy, 0, 0, 0, 0, sz, 0, 0, 0, 0, 1]
    translate = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, tx, ty, tz, 1]
    return _multiply(translate, _multiply(rotation, scale))


def _apply(matrix, point):
    x, y, z = point
    return tuple(
        matrix[row] * x + matrix[4 + row] * y + matrix[8 + row] * z + matrix[12 + row]
        for row in range(3)
    )


def bounds(gltf):
    """``(min, max)`` corners of the default scene in model units, or None."""
    nodes = gltf.get("nodes", [])
    meshes = gltf.get("meshes", [])
    accessors = gltf.get("accessors", [])
    scenes = gltf.get("scenes", [])
    scene = scenes[gltf.get("scene", 0)] if scenes else {"nodes": range(len(nodes))}
    low, high = [math.inf] * 3, [-math.inf] * 3
    seen = set()

    def visit(index, parent):
        if index in seen or not 0 <= index < len(nodes):
            return
        seen.add(index)
        node = nodes[index]
        matrix = _multiply(parent, _node_matrix(node))
        mesh_index = node.get("mesh")
        if mesh_index is not None and 0 <= mesh_index < len(meshes):
            for primitive in meshes[mesh_index].get("primitives", []):
                position = primitive.get("attributes", {}).get("POSITION")
                if position is None or not 0 <= position < len(accessors):
                    continue
                accessor = accessors[position]
                if "min" not in accessor or "max" not in accessor:
                    continue
                a, b = accessor["min"], accessor["max"]
                for corner in [
                    (x, y, z)
                    for x in (a[0], b[0])
                    for y in (a[1], b[1])
                    for z in (a[2], b[2])
                ]:
                    point = _apply(matrix, corner)
                    for axis in range(3):
                        low[axis] = min(low[axis], point[axis])
                        high[axis] = max(high[axis], point[axis])
        for child in node.get("children", []):
            visit(child, matrix)

    identity = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    for index in scene.get("nodes", []):
        visit(index, identity)
    if low[0] == math.inf:
        return None
    return low, high


def model_size(data, default=0.3):
    """The longest horizontal extent (x or z; glTF's y is up) in metres, clamped."""
    try:
        gltf, _binary = parse(data)
        box = bounds(gltf)
    except (GlbError, TypeError, ValueError, IndexError, KeyError):
        return default
    if box is None:
        return default
    low, high = box
    size = max(high[0] - low[0], high[2] - low[2])
    if not math.isfinite(size) or size <= 0:
        return default
    return round(min(max(size, MIN_SIZE), MAX_SIZE), 3)


# ---- packing ------------------------------------------------------------------------------


def _resolve(base, uri):
    """A file path relative to the .gltf; refuses paths that leave its folder."""
    path = posixpath.normpath(posixpath.join(posixpath.dirname(base), unquote(uri)))
    if path.startswith("../") or path == ".." or path.startswith("/"):
        raise GlbError(_("The model refers to a file outside its folder."))
    return path


def _load(uri, base, files):
    if uri.startswith("data:"):
        try:
            return base64.b64decode(uri.split(",", 1)[1])
        except (IndexError, ValueError):
            raise GlbError(_("The model has a broken embedded file.")) from None
    path = _resolve(base, uri)
    if path not in files:
        raise GlbError(_("The model's file %(path)s is missing.") % {"path": path})
    return files[path]


def pack(gltf_path, files):
    """One .glb from a .gltf and its files (``{path: bytes}``, paths relative to the archive)."""
    try:
        gltf = json.loads(files[gltf_path].decode("utf-8"))
    except (KeyError, UnicodeDecodeError, ValueError, RecursionError):
        raise GlbError(_("The .gltf file is broken.")) from None
    if not isinstance(gltf, dict):
        raise GlbError(_("The .gltf file is broken."))
    binary = bytearray()

    def append(data):
        binary.extend(b"\0" * (-len(binary) % 4))
        offset = len(binary)
        binary.extend(data)
        return offset

    offsets = [
        append(_load(buffer.get("uri", ""), gltf_path, files))
        for buffer in gltf.get("buffers", [])
    ]
    for view in gltf.get("bufferViews", []):
        view["byteOffset"] = view.get("byteOffset", 0) + offsets[view["buffer"]]
        view["buffer"] = 0
    views = gltf.setdefault("bufferViews", [])
    for image in gltf.get("images", []):
        uri = image.pop("uri", None)
        if uri is None:
            continue
        data = _load(uri, gltf_path, files)
        mime = image.get("mimeType") or IMAGE_TYPES.get(
            posixpath.splitext(unquote(uri).split("?")[0])[1].lower()
        )
        if not mime:
            raise GlbError(_("The model uses an unsupported image type."))
        image["mimeType"] = mime
        views.append({"buffer": 0, "byteOffset": append(data), "byteLength": len(data)})
        image["bufferView"] = len(views) - 1
    binary.extend(b"\0" * (-len(binary) % 4))
    gltf["buffers"] = [{"byteLength": len(binary)}] if binary else []
    if not binary:
        gltf.pop("buffers")
    text = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 4)
    chunks = struct.pack("<II", len(text), JSON_CHUNK) + text
    if binary:
        chunks += struct.pack("<II", len(binary), BIN_CHUNK) + bytes(binary)
    glb = MAGIC + struct.pack("<II", 2, 12 + len(chunks)) + chunks
    parse(glb)
    return glb
