# Componentes de terceiros

O Capta é um projeto independente. Ele não copia código, interface, marca ou recursos de nenhum outro aplicativo. O código-fonte do Capta para Windows está sob a licença MIT (veja `LICENSE`). O app Android está sob a GPL-3.0 (veja `android/LICENSE`).

Os programas abaixo são de terceiros. Eles vão junto nos instaladores ou são baixados pelo app, cada um com a sua licença.

## Windows (CaptaSetup.exe)

| Componente | Licença | Origem |
|---|---|---|
| Python 3.14 | PSF License | https://www.python.org |
| yt-dlp | Unlicense (domínio público) | https://github.com/yt-dlp/yt-dlp |
| yt-dlp-ejs | Unlicense | https://github.com/yt-dlp/ejs |
| ffmpeg / ffprobe (build GPL) | GPL-3.0 | https://github.com/BtbN/FFmpeg-Builds (código-fonte: https://ffmpeg.org) |
| Deno | MIT | https://github.com/denoland/deno |
| curl_cffi | MIT | https://github.com/lexiforest/curl_cffi |
| pystray | LGPL-3.0 | https://github.com/moses-palmer/pystray |
| Pillow | MIT-CMU | https://python-pillow.org |
| requests, urllib3, certifi, websockets, brotli, mutagen, pycryptodomex | Apache-2.0 / MIT / MPL-2.0 / BSD / GPL-2.0+ (mutagen) | PyPI |

Pacote opcional "Legendas por IA":

| Componente | Licença | Origem |
|---|---|---|
| faster-whisper | MIT | https://github.com/SYSTRAN/faster-whisper |
| CTranslate2 | MIT | https://github.com/OpenNMT/CTranslate2 |
| ONNX Runtime | MIT | https://github.com/microsoft/onnxruntime |
| PyAV, tokenizers, huggingface_hub, numpy, sentencepiece | BSD / Apache-2.0 | PyPI |

Baixados pelo app só quando a pessoa usa a função (não vão no instalador):

- Modelos Whisper convertidos (MIT), do Hugging Face.
- Modelos de tradução offline do Argos Translate (licenças nos próprios pacotes).

## Android (Capta-*.apk)

| Componente | Licença | Origem |
|---|---|---|
| youtubedl-android (yt-dlp, Python, ffmpeg para Android) | GPL-3.0 | https://github.com/JunkFood02/youtubedl-android |
| AndroidX / Jetpack Compose | Apache-2.0 | https://developer.android.com/jetpack |
| Coil | Apache-2.0 | https://github.com/coil-kt/coil |

## Serviços online

- **GitHub Releases:** o app consulta só para saber se existe versão nova.
- **Google Tradutor:** usado só se a pessoa escolher essa opção nas legendas por IA.

Nenhum dado pessoal é enviado. O Capta não tem servidor próprio nem coleta estatísticas de uso.
