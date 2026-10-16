# Vendored libraries of the table client

Unmodified ES module builds from npm, loaded by `DiceTray.js` with a dynamic `import()` on the first
dice roll only. `importmap.py` versions them like every other table module.

| file | package | source file in the package | licence | sha256 |
|---|---|---|---|---|
| `three-0.169.0.module.min.js` | [three](https://www.npmjs.com/package/three) 0.169.0 | `build/three.module.min.js` | MIT, `LICENSE-three.txt` | `f7cee3c7533449a1505cc12cb5128b89e3d4fd3d7ea62b05f9f5464a217472ee` |
| `cannon-es-0.20.0.js` | [cannon-es](https://www.npmjs.com/package/cannon-es) 0.20.0 | `dist/cannon-es.js` | MIT, `LICENSE-cannon-es.txt` | `f0700cbd3a482954949b9d58c1b0f76dcc74767750297647a39d8c40dd63d37c` |

To update one, run `npm pack <package>@<version>`, copy the same file under the new versioned name,
copy its `LICENSE`, update the path in `DiceTray.js` (`VENDOR`) and this table.
