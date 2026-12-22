# Upstream sources

This private workspace combines two public projects and keeps their licenses
inside the corresponding directories.

| Directory | Upstream | Baseline revision | License |
| --- | --- | --- | --- |
| `miniskydive/` | [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) | `19013b5915ab38c379f2b08d48a160fa17e654bd` | Apache-2.0 |
| `skydive-in-robotics/` | [619lyz/skydive-in-robotics](https://github.com/619lyz/skydive-in-robotics) | `5ec0550ab2501aa4d5fa900faa622c9620ab0cc5` | MIT |

The initial Git history imports each upstream tree separately and then joins
them in a merge commit. Later commits contain the local modifications.
`integrations/valen/` contains the local loopback bridge used during the
MiniSkydive setup and its tests.
