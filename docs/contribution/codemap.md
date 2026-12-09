# Code Map

The [code map](https://gramaziokohler.github.io/compas_timber/codemap/) shows the COMPAS Timber code base as a 3D city you can walk through, to help developers find their way around the code.

- Each **building** is a group of files that depend on each other and change together (or the folders they are filed in).
- Each **floor** is a file, as tall as its lines.
- **Pipes** are dependencies between files.
- Further overlays show complexity, duplication, recent changes, test reach and who knows which part of the code.

The map is rebuilt from the `main` branch on every push with [gramaziokohler/codemap](https://github.com/gramaziokohler/codemap). Its configuration lives in [`.github/codemap.toml`](https://github.com/gramaziokohler/compas_timber/blob/main/.github/codemap.toml).

[Open the code map](https://gramaziokohler.github.io/compas_timber/codemap/){ .md-button }
