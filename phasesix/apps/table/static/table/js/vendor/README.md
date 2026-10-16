# Vendored libraries of the table client

ES module builds from npm, loaded with a dynamic `import()` only when needed: three.js and cannon-es
by `DiceTray.js` on the first dice roll, three.js and the glTF loader by `PropLayer.js` on the first
3D prop. `importmap.py` versions them like every other table module. The two three.js addons are
unmodified except for their import specifiers, which point at the vendored files (`'three'` →
`'./three-0.169.0.module.min.js'`, `'../utils/BufferGeometryUtils.js'` →
`'./three-0.169.0-BufferGeometryUtils.js'`); the hashes are those of the files in the package.

| file | package | source file in the package | licence | sha256 |
|---|---|---|---|---|
| `three-0.169.0.module.min.js` | [three](https://www.npmjs.com/package/three) 0.169.0 | `build/three.module.min.js` | MIT, `LICENSE-three.txt` | `f7cee3c7533449a1505cc12cb5128b89e3d4fd3d7ea62b05f9f5464a217472ee` |
| `three-0.169.0-GLTFLoader.js` | three 0.169.0 | `examples/jsm/loaders/GLTFLoader.js` | MIT, `LICENSE-three.txt` | `6f1719dcc6a179d30273dfb0de07a8c898a7981f7b08e600b446387f5967371f` |
| `three-0.169.0-BufferGeometryUtils.js` | three 0.169.0 | `examples/jsm/utils/BufferGeometryUtils.js` | MIT, `LICENSE-three.txt` | `c25b7930e570e9ec56173cd3b866ec8d2e10016630db3937efb439daf1cedbf6` |
| `cannon-es-0.20.0.js` | [cannon-es](https://www.npmjs.com/package/cannon-es) 0.20.0 | `dist/cannon-es.js` | MIT, `LICENSE-cannon-es.txt` | `f0700cbd3a482954949b9d58c1b0f76dcc74767750297647a39d8c40dd63d37c` |

To update one, run `npm pack <package>@<version>`, copy the same file under the new versioned name,
copy its `LICENSE`, update the paths in `DiceTray.js` and `PropLayer.js` (`VENDOR`) and this table.
For the addons, rewrite their `from 'three'` (and the BufferGeometryUtils path) as above.
