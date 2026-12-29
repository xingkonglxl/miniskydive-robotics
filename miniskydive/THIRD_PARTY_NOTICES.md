# MiniSkydive third-party notices

Components vary by platform. The following notices cover assets and native
binaries copied or installed by the release scripts. Other Python packages
installed at build time (macOS) or on first launch (Windows and Linux) retain
their own terms in the installed package metadata; release maintainers should
archive the exact resolved versions with each build.

## Local speech

SenseVoiceSmall by FunAudioLLM / FunASR, Alibaba Group.
[Original model](https://huggingface.co/FunAudioLLM/SenseVoiceSmall) ·
[FunASR Model License v1.1 and SenseVoiceSmall clarification](https://github.com/QwenAudio/SenseVoice/blob/main/MODEL_LICENSE.md)
([local copy](licenses/SenseVoice-Model-LICENSE.md)).

The INT8 ONNX conversion and vocabulary are from
[csukuangfj's sherpa-onnx model repository](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/tree/2365baeacb507f821a0c8120fcee3d484dba7a07).
The model license covers the underlying weights, including conversions. It does
not replace the separate terms for runtime code or third-party additions.

- [Silero VAD v6.2.1](https://github.com/snakers4/silero-vad/tree/v6.2.1)
  (ONNX): [MIT](licenses/Silero-VAD-LICENSE.txt).
- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx/releases/tag/v2.0.4)
  (Android AAR 2.0.4): [Apache-2.0](LICENSE).
- [ONNX Runtime](https://github.com/microsoft/onnxruntime), including the runtime
  linked in the Android AAR: [MIT](licenses/ONNX-Runtime-LICENSE.txt).

## Android application

- Kotlin standard library and `org.jetbrains.kotlinx:kotlinx-coroutines-*` 1.8.1:
  Apache-2.0 ([license](LICENSE)).
- `androidx.core:core-ktx` 1.13.1 and `androidx.appcompat:appcompat` 1.7.0:
  Apache-2.0 ([license](LICENSE)).
- `com.squareup.okhttp3:okhttp` 4.12.0 and its Okio dependency:
  Apache-2.0 ([license](LICENSE)).

Check the resolved Gradle dependency report and transitive notices before
distributing an APK.

The macOS companion links only Apple system frameworks and has no third-party
Swift package dependencies.

## Application and runtimes

- Modified [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive):
  [Apache-2.0](LICENSE). See UPSTREAMS.md for the imported revision.
- [uv 0.14.0](https://github.com/astral-sh/uv/releases/tag/0.14.0)
  (Windows and Linux): [Apache-2.0](LICENSE) or [MIT](licenses/uv-LICENSE-MIT.txt).
- [Go](https://go.dev/) standard library and runtime embedded in the optional
  Linux and Windows desktop launchers: BSD-3-Clause
  ([license](licenses/Go-LICENSE.txt)) and the
  [additional patent grant](licenses/Go-PATENTS.txt). The recorded license files
  come from [Go 1.22.0](https://github.com/golang/go/tree/go1.22.0). Check the
  actual compiler version and its notices before distributing a native build.
- CPython 3.12.16 from [python-build-standalone 20261215](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215)
  (macOS): Python Software Foundation license and bundled notices in both
  [licenses/Python-3.12-LICENSE.txt](licenses/Python-3.12-LICENSE.txt) and, inside the DMG,
  MiniSkydive.app/Contents/Resources/backend/python/lib/python3.12/LICENSE.txt.

## Desktop audio

- [sounddevice 0.5.6](https://github.com/spatialaudio/python-sounddevice/tree/0.5.6):
  [MIT](licenses/sounddevice-LICENSE.txt).
- [PortAudio v19.7.0](https://github.com/PortAudio/portaudio/tree/v19.7.0):
  [MIT](licenses/PortAudio-LICENSE.txt). The macOS and Windows packages may use
  PortAudio binaries built from this tag and distributed with `sounddevice`.
  macOS drops non-macOS DLLs. Windows installs `sounddevice` separately on first
  launch and leaves the wheel contents intact.

The sounddevice notice comes from its 0.5.6 wheel. PortAudio's license follows
the upstream tag above, with trailing spaces removed.
