# Upstream sources

This repository combines two public projects and keeps their upstream licenses
inside the corresponding directories.

| Directory | Upstream | Baseline revision | License |
| --- | --- | --- | --- |
| `miniskydive/` | [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) | `19013b5915ab38c379f2b08d48a160fa17e654bd` | Apache-2.0 |
| `skydive-in-robotics/` | [619lyz/skydive-in-robotics](https://github.com/619lyz/skydive-in-robotics) | `5ec0550ab2501aa4d5fa900faa622c9620ab0cc5` | MIT |

The initial Git history imports each upstream tree separately and then joins
them in a merge commit. Later commits contain the local modifications.
`integrations/valen/` contains the optional loopback bridge and its tests.

The upstream licenses cover the imported trees and their derived files. Original
code and documentation added to this repository by MiniSkydive Robotics Lab
(xingkonglxl) are licensed under the Apache License 2.0 in the repository-root
`LICENSE` (included as `LICENSE-APACHE.txt` in offline simulator packages). The
recordings and poster images under `skydive-in-robotics/web/demos/`, plus
the looping previews under `docs/previews/`, are licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/);
attribution: MiniSkydive Robotics Lab (xingkonglxl),
https://github.com/xingkonglxl/miniskydive-robotics. Third-party components and
assets retain their separate terms and notices.

The real-time replay collection includes GPT-6.3 Astra · low recordings and
self-hosted DeepSeek V4.1 Flash (1214) · OFF recordings. The replay page
highlights complex multi-stage tasks by default and keeps simpler historical
samples accessible from the
[benchmark report](https://github.com/xingkonglxl/miniskydive-robotics/tree/main/performance/results/deepseek-20261229/).

## MiniSkydive selective sync

The import baseline remains `19013b5915ab38c379f2b08d48a160fa17e654bd`. The current
selective sync reviewed upstream `main` through
`3c226bec170be70a6e536a2414df216b1cb6598c` and added these fixes on top of the
earlier `dcd095abbcc23d3f35b64e15087e6e940232bda9` sync:

- **Coordinate and reflection consistency:** action prompts and post-action plans carry
  the configured coordinate space (`6ec3e89`), including normalized-mode handshakes;
  reasoning-only responses retry JSON without introducing two adjacent user messages
  (`60650cf`).
- **Official DeepSeek fast mode:** only the exact `api.deepseek.com` host receives
  top-level `thinking=disabled` and the corresponding reflection effort handling;
  loopback/self-hosted endpoints and the Responses bridge keep their existing request
  format (`5091030`, `c852843`).
- **Audio input:** the shared microphone queue drops incoming chunks instead of raising
  `QueueFull` (`fe6bc2a`); an explicit empty WebSocket final discards the current partial
  (`0ed5c4d`); Qwen3/SenseVoice control tags are removed before recognized text enters a
  session across local, HTTP, WebSocket, and Android ASR paths (`98238b3`, text-cleaning
  subset).
- **Display binding:** late metadata or results update only the newest target sequence,
  frames carry their display id, and the macOS client reports the resolved display for
  successful frame requests (`9460d70`, `496abeb`, `5abe0f8`, display-only subset). Local
  hardening keeps each action bound to the frame the model saw and rejects stale
  cross-display input in Python and Swift while keeping replies and mouse release available.
- **macOS input:** scroll uses the requested direction, clamps extreme values without
  overflow, and rejects malformed payloads (`14792fb`, locally hardened).
- **MCP and console:** HTTP 200 task failures become MCP errors, and a failed post-action
  screenshot preserves the completed action summary (`5f98b19`, `00a78ea`); Stop remains
  visible in every work phase and final recognized speech reaches the Web Console
  (`4a23acc`, `c57eb28`).
- **Platform robustness:** Android readiness follows the selected ADB serial
  (`7b67407`); context timestamps tolerate Windows CRT errors for naive 1970 values
  (`ea82529`); Windows/Linux callers share the local invalid-command isolation fix for
  batch results (`2dbf1dd`, safety subset).

The previous selective sync through `dcd095abbcc23d3f35b64e15087e6e940232bda9` had
already adapted these fixes:

- **Local API and startup:** HTTP and WebSocket Host and Origin checks guard
  against cross-site requests and DNS rebinding (`91376a2`). CLI startup
  diagnostics and the warning for listeners beyond loopback cover the
  relevant part of `66f0b37`.
- **Audio and cancellation:** Silero load failures fall back to energy VAD
  (`8049212`); the macOS and Windows installers continue when optional weights cannot be
  downloaded (`2939c1b`); a macOS guard covers missing input devices
  (`9cd2a19`); and Stop cancels pending speech recognition and queued partial
  submissions (`56b4f89`, `2c5f6b8`).
- **Frames and history:** Windows assigns frame sequence numbers at publication
  so streamed and requested screenshots stay paired with their metadata or
  result (`fb278ec`). Screen watch uses the referenced frame (`2efe345`) and
  tolerates idle archive I/O failures (`fd485b0`); background frame archival
  also includes the keyword-only label correction (`787cc22`). Appended history
  events carry stable `event_id` and writer identifiers (`6200b68`,
  `f87512a`), and task summaries include `total_steps` (`f0cd765`).
- **Desktop clients and MCP:** The Windows client keeps offline text in the
  editor, gives each WebSocket its own send queue so stale commands cannot
  replay on reconnect, and applies a retry delay after clean disconnects
  (`c99541c`, `3ce4eeb`). MCP stdio handles Windows pipe EOF (`9cd2a19`).
- **Input and launch:** Windows maps the last screenshot pixel to the last
  display pixel (`9fc3599`). Windows and Android scroll directions, Android
  horizontal scroll, and Windows pixel-to-wheel-tick scaling follow the shared
  protocol (`6b9ce67`). Windows `open_app` rejects shell metacharacters and
  uses `os.startfile` without a `cmd.exe` fallback; batch script status
  messages avoid accidental output redirection (`dcd095a`).

Local adaptations extend the Windows frame pairing fix to Linux through a
shared publisher and reuse the Linux wheel scaling rule on Windows. The
local `GoalRunner`, GPT/DeepSeek reasoning controls, GPT fast loop and
Responses bridge remain workspace extensions.

This is a selective sync, not a rebase or a release upgrade. The Windows UI
redesign and localization, Skydive-Arena, macOS 13/Intel packaging and UI
customization, capture-settings synchronization, launcher port fallback,
`cmd.exe` Bash hardening, the x64 UIPI handle-prototype portion of `9cd2a19`,
TTS and parallel ASR profiles, automatic history deletion, and platform-only
performance or launcher changes remain upstream-only. The normalized pointer
calibration briefly added by `9fc3599` was reverted upstream in `83b6746` and is
intentionally not included. The shared microphone, display-ordering, ASR, MCP,
console, and command-isolation patches were validated with Python/WebSocket/Swift
tests; native Android, Linux/Wayland, Windows, and physical multi-display runs
remain platform verification work.
