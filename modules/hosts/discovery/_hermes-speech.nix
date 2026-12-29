{pkgs}: let
  release = tag: name: hash:
    pkgs.fetchurl {
      url = "https://github.com/k2-fsa/sherpa-onnx/releases/download/${tag}/${name}.tar.bz2";
      inherit hash;
    };
  runtime = release "v1.13.8" "sherpa-onnx-v1.13.8-linux-x64-shared" "sha256-wL23kH06dLuh1V0iv02fp1WGzxUwYU6+iKJ7kRjgFcQ=";
  whisper = release "asr-models" "sherpa-onnx-whisper-base" "sha256-kRsgg+/XwNyirDs1i3UiJmDcCftxbWT7/EF7psmf894=";
  faber = release "tts-models" "vits-piper-pt_BR-faber-medium" "sha256-et0/kjrWvCXKihkoBf0aZNGziT5GEcSpcZVFqCUDmoM=";
in
  # These binaries run inside the upstream x86_64 Debian image, using its loader.
  pkgs.runCommand "romozina-speech" {} ''
    mkdir -p $out/{asr,tts}
    tar -xjf ${runtime} -C $out --strip-components=1 --wildcards \
      '*/bin/sherpa-onnx-offline' '*/bin/sherpa-onnx-offline-tts' '*/lib/libonnxruntime.so'
    tar -xjf ${whisper} -C $out/asr --strip-components=1 --wildcards '*/base-*.int8.onnx' '*/base-tokens.txt'
    tar -xjf ${faber} -C $out/tts --strip-components=1
    cp ${./_hermes-voice.py} $out/voice.py
  ''
