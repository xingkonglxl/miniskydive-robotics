<div align="center">
  <a href="https://xingkonglxl.github.io/miniskydive-robotics/"><img src="skydive-in-robotics/web/assets/panda-star.webp" width="96" alt="Franka Panda gripper holding a yellow star" /></a>
  <h1>MiniSkydive Robotics Lab</h1>
  <p><strong>English</strong> &nbsp;|&nbsp; <a href="README.zh-CN.md">简体中文</a></p>
  <p><strong>Control a robot arm in your browser or let a vision model plan each move from the main and wrist cameras.</strong></p>
  <p>
    <strong><a href="https://xingkonglxl.github.io/miniskydive-robotics/">Launch simulator →</a></strong> &nbsp;·&nbsp;
    <a href="https://xingkonglxl.github.io/miniskydive-robotics/web/index.html?task=spatial06&amp;control=axis#sim">Single arm · Bowl to plate</a> &nbsp;·&nbsp;
    <a href="https://xingkonglxl.github.io/miniskydive-robotics/web/dual/index.html?task=fruit_dispatch">Dual arms · Apple handoff</a> &nbsp;·&nbsp;
    <a href="https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html">Watch replays</a>
  </p>
</div>

**50 single-arm tasks and 60 dual-arm tasks** run in a desktop browser. Manual control requires no installation, account or API key. Connect the MiniSkydive desktop assistant to give voice commands. The simulator controls and task descriptions are in Chinese.

[Get started](#try-it-now) · [Visual duplex control (experimental)](#duplex) · [Self-hosted DeepSeek](#deepseek-local) · [Benchmarks (Chinese)](performance/results/deepseek-20261229/) · [Desktop assistant](#miniskydive)

<a id="实时操作回放"></a>

## Real-time replays

Click a preview to play the recording. Times run from the first frame to the observation after the last action, including time spent waiting for the model. The previews loop at **1× speed** and include the final check after the timed segment.

<a id="deepseek-local"></a>

### Self-hosted DeepSeek V4.1 Flash (1214) · OFF

| Dual-arm · Pot lift | Dual-arm · Balanced load |
| :---: | :---: |
| [![Both grippers clamp the side handles and lift the pot level](docs/previews/deepseek_lift_pot.webp)](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html?clip=deepseek-local-off-lift_pot-2)<br>**Dual-arm pot lift · 5.3 s** | [![Both arms lift a tray holding a glass and a milk carton](docs/previews/deepseek_tray.webp)](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html?clip=deepseek-local-off-balanced_tray-1)<br>**Balanced tray lift · 5.8 s** |

### GPT-6.3 Astra · low

| Single-arm operation | Dual-arm collaboration |
| :---: | :---: |
| [![Single arm bridges a green beam across two posts](docs/previews/arch_beam.webp)](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html?clip=arch_beam)<br>**Single-arm · Bridge two posts · 13.9 s** | [![Dual arms clear the central podium and place the red block on it](docs/previews/stage_clear.webp)](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html?clip=stage_clear)<br>**Dual-arm · Replace a block on the podium · 43.1 s** |
| [![Single arm moves the black bowl from a white ramekin onto a white plate](docs/previews/spatial06.webp)](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html?clip=spatial06)<br>**Single-arm · Bowl onto plate · 28.3 s** | [![The right arm moves an apple to the center platform and the left arm transfers it to a plate](docs/previews/fruit_dispatch.webp)](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html?clip=fruit_dispatch)<br>**Dual-arm · Apple handoff · 47.3 s** |
| [![Single arm lowers a blue ring over an orange post](docs/previews/ring.webp)](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html?clip=ring)<br>**Single-arm · Ring onto post · 22.7 s** | [![Dual arms carry a long beam over a central post](docs/previews/barrier.webp)](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html?clip=barrier)<br>**Dual-arm · Beam over obstacle · 28.4 s** |

[Full-size previews](docs/previews/README.md) (Chinese captions) · [DeepSeek and GPT benchmark report](performance/results/deepseek-20261229/closed-loop-summary.md) (Chinese)

Recordings and poster images used by the replay gallery, plus the previews under `docs/previews/`, are licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/),
attribution **MiniSkydive Robotics Lab (xingkonglxl)**, source
[MiniSkydive Robotics Lab](https://github.com/xingkonglxl/miniskydive-robotics).

<a id="立即体验"></a>

## Try it now

Use search on the [simulator home page](https://xingkonglxl.github.io/miniskydive-robotics/) to filter tasks by object, scene name or goal, or open the [single-arm numeric focus layout](https://xingkonglxl.github.io/miniskydive-robotics/web/index.html?control=numeric#focus). Try entering `0 0 10` in an increment field and pressing Enter to move the gripper up by 10 mm. Dual-arm mode supports independent and synchronized motion; 10 [asymmetric cooperation tasks](skydive-in-robotics/docs/dual.md#非对称协作) require the two arms to divide the work.

In the [replay gallery](https://xingkonglxl.github.io/miniskydive-robotics/web/demos/index.html), filter by model or arm type, pause, scrub through a clip or switch to full screen. Select **打开原布局** (Open original layout) to try the same task. The physics simulation runs locally in the browser and requires WebGL, WebAssembly and `DecompressionStream`.

<details>
<summary>Optional: download the complete offline bundle (simulator + all recordings)</summary>

[Download the offline bundle (ZIP)](https://github.com/xingkonglxl/miniskydive-robotics/archive/refs/heads/gh-pages.zip) · [Browse the standalone-site branch](https://github.com/xingkonglxl/miniskydive-robotics/tree/gh-pages)

Extract the archive and open `index.html` in its root for the task catalog, or open `web/demos/index.html` to watch the recordings.
The bundle includes MuJoCo WebAssembly, Three.js, 28 Kenney CC0 food models and all other models and materials, so it runs without a network connection.

</details>

**Voice control (macOS):** The simulator page itself does not capture audio. Open the [MiniSkydive desktop assistant](miniskydive/README.md#quick-start), choose a vision model and local speech recognition, and turn on the floating microphone. After granting Screen Recording permission you can rehearse; to click and type, grant Accessibility permission and turn on **Drive mode** (桌面控制). For example, say “Move the gripper up 10 mm” on the single-arm numeric screen.

## Change the target in the same layout

Both the single-arm and dual-arm pages let you click the pencil beside the goal, enter a sentence and press Enter. Objects, grasp state and camera stay where they are. Changing the description does not automatically create new objects, collision bodies, manipulation skills or success criteria; verify the goal visually. To have the model act on it, explicitly ask for the new goal in an MCP session, or pass `--goal` multiple times in a controlled benchmark ([continuous-task example](performance/BENCHMARK.md#受控-responses-闭环)).

<a id="独立站点部署"></a>

## Standalone site deployment

GitHub Pages publishes from the root of the `gh-pages` branch. Its root `index.html` is the task catalog, while `web/` contains the simulators, recordings and dependencies. All site links are relative, so the same directory also runs offline.

Build and verify an offline bundle with the same layout as the standalone site from the repository root. The build requires only Python 3. Offline verification also needs Playwright and Chrome, so first create the root `.venv` as described [below](#miniskydive) and install `performance/requirements.txt`. `check_package.py` checks all 110 task entries, search and arm-type filters, the four primary entry points, real actions and replay playback:

```sh
.venv/bin/python skydive-in-robotics/packaging/package_sim.py --output /tmp/MiniSkydive-Simulator.zip
.venv/bin/python skydive-in-robotics/packaging/check_package.py /tmp/MiniSkydive-Simulator.zip
```

To update the site, replace `index.html`, `LICENSE.txt`, `LICENSE-APACHE.txt`, `UPSTREAMS.md` and the entire `web/` directory in the `gh-pages` worktree with the corresponding files from the extracted `MiniSkydive-Simulator/` directory, review the changes and commit them. Keep entry points and assets in the same relative positions.
The offline site reads resources from `file://` by default; `web/assets/food.js` and `web/licenses/food.txt` are bundled with the other models and licenses.

<a id="本地启动与直达入口"></a>

## Local launch and direct URLs

```bash
python3 -m http.server 8017 --bind 127.0.0.1 --directory skydive-in-robotics/web
```

After the server starts, open these URLs in a local browser:

| Entry point | URL | Description |
| --- | --- | --- |
| Single-arm numeric focus | `http://127.0.0.1:8017/index.html?control=numeric#focus` | `?control=numeric#focus` opens the compact numeric layout on the tabletop bowl task, showing both camera views and base-frame XYZ inputs. |
| Single-arm numeric full page | `http://127.0.0.1:8017/index.html?control=numeric#sim` | `?control=numeric#sim` retains the full page and 50-task menu; choose any single-arm task, then enter a relative increment or target coordinates. |
| Single-arm drag control | `http://127.0.0.1:8017/index.html?control=axis#sim` | On the full page, drag the 3D axes to translate or rotate the gripper and drag the main view to adjust the camera. |
| Dual-arm simulator | `http://127.0.0.1:8017/dual/index.html` | Each arm has XYZ arrows and rotation rings, controllable independently or together; hold Shift for fine adjustment, or switch to buttons or increment inputs. |

The numeric panel accepts a relative increment such as `10 -5 0` followed by Enter, or you can switch to **目标** (Target) to enter absolute coordinates in the robot base frame. The full console `?control=axis#sim` also provides per-axis `1/5/10/25/50 mm` nudge buttons and drag controls. `#focus` enters a more compact layout with more space for both camera views; `#sim` keeps the full page. Changing the layout or using `file://` does not shorten model inference time; to cut round trips, have MiniSkydive click the input field, type the XYZ values and press Enter in one response.

The single-arm menu searches by scene ID, name, category or instruction and filters by category. When the menu opens, search receives focus; `↑` / `↓` move between matches, `Enter` selects the first match below the search field, and `Esc` closes the menu. Dual-arm tasks use a native dropdown grouped by category and support keyboard selection. You can also open any task via `?task=<ID>`, for example `index.html?task=apple_dish&control=axis#sim` or `dual/index.html?task=breakfast`.

## Built-in tasks

### Single arm: 50 tasks

The first five entries below come from upstream `619lyz/skydive-in-robotics`; the letter stack and can retrieval tasks were added in this repository.

| Scene | ID | Goal |
| --- | --- | --- |
| Tabletop bowl pickup | `spatial03` | Move the black bowl from the center of the table onto the white plate |
| Bowl onto plate | `spatial06` | Remove the black bowl from the white ramekin and place it on the white plate |
| Block placement | `block` | Place the red A block inside the red frame |
| Can storage | `can` | Place the yellow drink can inside the teal storage basket |
| Ring onto post | `ring` | Put the blue ring onto the orange post |
| Letter stack | `stack` | Stack the red A block on top of the blue B block |
| Can retrieval | `serve` | Take the yellow can out of the basket and place it upright on the round purple coaster |

The other 43 tasks are parametric tabletop tasks added in this repository: **Fresh Market** (12), **Kitchen Meals** (13), **Workshop Assembly** (15) and **Everyday Storage** (3).

### Dual arm: 60 tasks

The pot lift and block stack below come from the same upstream project; two-color sorting was added in this repository.

| Scene | ID | Goal |
| --- | --- | --- |
| Dual-arm pot lift | `lift_pot` | Clamp both pot handles with the two grippers and lift the pot level off the table |
| Block stacking | `stack_blocks_two` | Work together to stack the green block on the red block |
| Two-color sorting | `sort_blocks_two` | Place the red single-dot block and green double-dot block in their matching marked frames, one arm per block |

The other 57 tasks are parametric tabletop tasks added in this repository: **Kitchen & Dining** (7), **Everyday Storage** (3), **Desk Organization** (1), **Assembly & Maintenance** (4), **Tabletop Layout** (4), **Stacking & Building** (8), **Cooperative Carrying** (11), **Central Handoff** (6), **Dual-Arm Sorting** (3) and **Asymmetric Cooperation** (10).
Search the catalog by ID, name or goal. Select a task in the simulator to see its instructions.

The simulator uses Franka Panda arms with an 80 mm maximum gripper opening. MCP accepts only XYZ increments and gripper actions, expressed in the robot base frame for single-arm tasks and a shared world frame for dual-arm tasks. Actions and collisions are simplified for simulation and should not be used directly for general real-robot control.

All tasks use MuJoCo WebAssembly physics and local material assets in the browser. The 10 scenes in the two tables above use their own models and collision shapes; parametric tabletop scenes use 28 Kenney Food Kit 2.0 CC0 food models and other local objects. Food models have full visual meshes but simplified collision shapes such as flat bases, cylinders and boxes. Plates, baskets, posts and sockets also use approximate boxes, cylinders, segmented ring hulls or primitive combinations, so they are not precision CAD collision models. Switching scenes resets the robot and props on single-arm pages; dual-arm pages also support seeded random layouts and synchronized control.

## Control the simulator with Claude Code / MCP

[Claude Code MCP usage and verification](performance/claude_sim_mcp.md) (Chinese) explains how to use five local stdio MCP tools to operate all 110 single-arm and dual-arm tasks: `reset` selects a scene, `set_goal` changes the goal without resetting, `act` applies numeric increments and gripper actions, `observe` refreshes the view, and `recall` compares one or two earlier images from the current episode. In the native Claude Code launcher, interactive single-arm selection defaults to `compact`, a named single-arm scene defaults to `metric`, and dual-arm always uses `raw`. The launcher limits each goal to 15 action batches or 180 seconds and ends with a summary of model and speed-tier receipts.

The [controlled Responses benchmark](performance/BENCHMARK.md#受控-responses-闭环) compares three image-history policies using the same simulator tools, with `compact` as the default for single-arm scenes and `raw` for dual-arm scenes. The default `adaptive` policy usually sends only the current image; the model can call `recall` when objects are occluded, multiple objects are hard to distinguish, or a failure needs review. When an action with an image fails, the frame before the action can also be attached automatically. `latest` sends only the newest image, while `full` resends all images; both disable `recall` and automatically attached frames. Native Claude Code clients decide how they handle image history, so the MCP server does not guarantee the same compression policy.

<a id="duplex"></a>

### Visual duplex control (experimental)

In the local Responses benchmark, the model starts planning from an early image while the simulator checks that the final XYZ move in a batch has settled. The next action waits for verification. If the scene changes significantly, the controller discards the result and asks the model to look again. Actions remain sequential, with only one model request in flight. This option does not apply to manual browser control or desktop voice commands.

[Install the benchmark dependencies](#miniskydive), start the [local bridge](#local-bridge-and-integration-checks), then run the dual-arm pot lift from the repository root:

```bash
.venv/bin/python -B performance/responses_loop_bench.py --scene lift_pot \
  --effort low --duplex --out-dir /tmp/skydive-duplex
```

Use `spatial03` instead of `lift_pot` for the single-arm bowl task. Choose a new output directory for each run and omit `--duplex` for the default serial baseline. Inspect `verified.jpg` before comparing times. Extra checks can outweigh the time saved. See [timing and results](performance/BENCHMARK.md#duplex) (Chinese).

## Privacy and data handling

- MiniSkydive sends your instructions, screenshots and relevant conversation history to the configured vision model. If you configure a fallback, requests may go to that endpoint after a failure. Remote speech recognition and real-time voice services receive audio.
- The desktop app stores API keys in **plain text** on disk, outside the system keychain. The locations are `~/Library/Application Support/Skydive-Agent/credentials.json` on macOS, `%LOCALAPPDATA%\MiniSkydive\settings.json` on Windows and `~/.config/miniskydive/settings.json` by default on Linux. Re-enter the key when you change endpoints. On macOS, re-enter older keys once if they were saved without an associated endpoint.
- For the CLI, supply keys through environment variables or `.env.local`. Keep the bridge token outside the repository. The packaging scripts use `miniskydive/config.example.toml`, which contains no credentials, and exclude your local `config.toml`, `.env.local` and bridge token.
- `allow_slow_bash` under `[agent]` is off by default. Setting it to `true` allows the model to run Bash commands during review, with your local user privileges and no sandbox.
- Session history, screenshots and benchmark logs are saved locally in `runs_dir` or the directory you pass to `--out-dir`. The standalone MCP server saves evidence only when you specify `--record-dir`. Check recordings, logs and other artifacts for personal information before sharing.

## Repository layout

- [miniskydive/](miniskydive/) — Desktop app and Python runtime based on MiG-NJU/MiniSkydive `19013b5`, with selected updates through [`3c226be`](UPSTREAMS.md). Includes GPT and DeepSeek reasoning controls, a faster GPT action loop, live frame handling, desktop control and tests.
- [skydive-in-robotics/](skydive-in-robotics/) — Browser simulator based on 619lyz/skydive-in-robotics `5ec0550`. Includes 50 single-arm and 60 dual-arm offline tasks, search and filters, instructions, keyboard navigation, 28 CC0 food models from Kenney, approximate collision geometry, relative and absolute XYZ controls in the robot base frame, and per-axis adjustments. The [packaging scripts](skydive-in-robotics/packaging/) build and verify the offline bundle.
- [performance/](performance/) — Browser control loops, screenshot and time-to-first-token measurements, Claude Code MCP tools and report generators. See the [benchmark guide](performance/BENCHMARK.md), [MCP guide](performance/claude_sim_mcp.md) and [report formats](performance/REPORTS.md) (in Chinese).
- [integrations/valen/](integrations/valen/) — A loopback-only Responses API bridge and its tests. The bridge reads its token from a local file outside the repository.
- [asr-test/transcribe.py](asr-test/transcribe.py), [verify_installed.py](verify_installed.py) and [verify_models.py](verify_models.py) — Local speech, WebSocket and model integration checks using synthetic images and speech.

## MiniSkydive

This repository distributes modified source code. It does not publish desktop or Android installers.
Run the following commands from the repository root. Python tests and benchmarks share a root `.venv` and require Python 3.11 or later:

```bash
python3 -c 'import sys; assert sys.version_info >= (3, 11), "MiniSkydive requires Python 3.11+"'
python3 -m venv .venv
.venv/bin/python -m pip install -e './miniskydive[dev]'
.venv/bin/python -m pytest -q miniskydive/tests -k 'not test_compiled_windows_exe_pe64_headers_and_zero_secrets'
```

The test command skips one Windows installer check that requires a local build in `miniskydive/dist/`.
The macOS source launcher uses a separate `miniskydive/.venv`, created by the installer. It requires macOS 14 or later and Xcode Command Line Tools. See the [desktop quick start](miniskydive/README.md#quick-start) or the guides for [Windows](miniskydive/docs/windows.md), [Linux](miniskydive/docs/linux.md) and [Android](miniskydive/docs/phone.md).

```bash
./miniskydive/install.sh
./miniskydive/start_app.sh
```

Configure your model endpoint locally before starting the app or backend, or enter an OpenAI-compatible vision model in the app settings.
The defaults are placeholders. Run `cp -n miniskydive/.env.example miniskydive/.env.local` and set
`SKYDIVE_API_BASE_URL`, `SKYDIVE_MODEL` and `SKYDIVE_API_TOKEN`.
You can edit the tracked `config.toml` for local experiments, but keep real keys in `.env.local` or environment variables.

Speech recognition runs locally by default. On first use, SenseVoice downloads its model and vocabulary if they are not cached, so you may need internet access.
If Silero VAD is missing or fails to load, the app falls back to energy detection (`energy`), which is more sensitive to background noise.
Latency depends on your hardware and audio. To install Silero weights in the test environment, run `.venv/bin/python -m pip install --no-deps silero-vad`.

### Benchmarks and reports

```bash
.venv/bin/python -m pip install -r performance/requirements.txt
.venv/bin/python -B performance/sim_bench.py --dry-run --sim-prompt --control axis \
  --out-dir /tmp/skydive-smoke
```

Install Chrome locally. The dry run operates the simulator in an isolated headless browser without calling a model.
Live benchmarks send simulator screenshots to your configured model service. Raw images and logs stay on your machine.
Pass the evidence directory explicitly to the report scripts. See [report inputs](performance/REPORTS.md) (in Chinese).

<a id="本机桥接与联调"></a>

### Local bridge and integration checks

In the floating panel, `/fast` sets reasoning effort to low. Use `/think` to check the current setting.
The service tier is separate. In a bridged GPT session, `/speed fast` requests `priority` and may increase usage.
`/speed default` removes the tier preference, as does reconnecting.
Use `/speed` to inspect the latest action and review responses separately. A `default` or unconfirmed tier does not indicate priority service.
The two stages can use different models, and a bridge alias alone does not identify a specific model build. The panel's `/deep` command does not change global routing.

The bridge in `integrations/valen/` forwards requests only on `127.0.0.1`. The upstream local service holds the model credentials.
The self-test uses temporary mock services:

```bash
npm --prefix integrations/valen test
```

The bridge is optional. The macOS app, Python runtime and Node service read `~/.config/miniskydive/bridge.json` at startup.
To use another file, set `SKYDIVE_BRIDGE_CONFIG` to its absolute path. Without this configuration, standard APIs still work, but the quick-switch buttons are hidden.
Replace the example ports and model IDs with your own:

```json
{
  "port": 41001,
  "upstream_port": 41002,
  "gpt": "vision-a",
  "deepseek": "vision-b",
  "token_file": "/absolute/path/to/bridge-token"
}
```

The bridge listens on `port`. An existing local adapter must serve `POST /responses` on `upstream_port`.
Store the token outside the repository in a file readable and writable only by its owner (mode `600`, 32–4096 visible ASCII characters).
If the DeepSeek response uses a different model ID, set `deepseek_receipt` to the one alias you accept.

Run `npm --prefix integrations/valen start`, restart the app and select GPT or DeepSeek.
For the CLI backend, set `SKYDIVE_API_BASE_URL=http://127.0.0.1:41001/v1` and the matching `SKYDIVE_MODEL` in `miniskydive/.env.local`. Benchmarks read the bridge configuration directly.

`verify_models.py` sends synthetic images through the bridge to check which models handled the action and review stages.
`verify_installed.py` checks the path from synthetic speech to a simulated click. It cannot confirm the service tier.
Register the macOS source installation path first, and make sure the local speech model, `say` and `afconvert` are available.

## Upstream projects and licenses

[UPSTREAMS.md](UPSTREAMS.md) lists the upstream versions and licenses, the changes included and excluded through MiniSkydive `3c226be`, and the media credits.
The original upstream `LICENSE` files are preserved. The simulator uses CC0 food models from Kenney Food Kit 2.0. See the [asset credits](skydive-in-robotics/web/licenses/food.txt) for sources and adaptations.

Original code and documentation by MiniSkydive Robotics Lab (xingkonglxl) are licensed under [Apache-2.0](LICENSE).
Imported and derived files in `miniskydive/` retain Apache-2.0; see the [third-party notices](miniskydive/THIRD_PARTY_NOTICES.md) for speech models and runtimes.
Imported and derived files in `skydive-in-robotics/` retain the MIT license. See [web/licenses/](skydive-in-robotics/web/licenses/) for third-party assets.
Upstream code, third-party components and assets remain subject to their respective licenses. See [UPSTREAMS.md](UPSTREAMS.md) for the full scope.
