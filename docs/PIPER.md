# Piper voice installation and license check

## Engine and model are separate licenses

Piper is now maintained at [OHF-Voice/piper1-gpl](https://github.com/OHF-Voice/piper1-gpl). The engine is GPL-3.0-or-later. Voice models have separate dataset/model cards and do not inherit a single blanket Piper license. Review the exact model card delivered with the exact voice you download; do not redistribute a model or its card without checking its terms.

## Suggested US English model

The default example is **`en_US-john-medium`**. The current voice catalog lists a 63.5 MB ONNX file. Its model card says US English, trained on LibriVox recordings listed as public domain, and fine-tuned from Kristin. The Piper commercial-use list currently includes this voice as public domain when the card/training chain matches. Voice and training data can be updated, so verify the copy actually downloaded and do not rely on the name alone.

The Piper project notes that model rights arise from the voice's training data and speaker, and that whether model weights are derivative works is unsettled. For commercial use, check the full model card and chain with appropriate counsel if needed. The project does not make a general guarantee about downstream voice rights.

## Install and download locally

```bash
.venv/bin/python -m pip install -e '.[tts]'
mkdir -p voices
.venv/bin/python -m piper.download_voices en_US-john-medium --download-dir voices
curl -L 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/john/medium/MODEL_CARD?download=true' \
  -o voices/MODEL_CARD-en_US-john-medium.md
```

The official downloader fetches the ONNX model and its `.onnx.json` config. Save the separate `MODEL_CARD` beside them. Review it and make sure the dataset license and training lineage match the intended use. The source model folder is [here](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/john/medium) and the standalone [MODEL_CARD](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/john/medium/MODEL_CARD).

Then set these local `.env` values:

```dotenv
PIPER_BIN=.venv/bin/piper
PIPER_MODEL_PATH=voices/en_US-john-medium.onnx
PIPER_MODEL_CARD_PATH=voices/MODEL_CARD-en_US-john-medium.md
PIPER_LENGTH_SCALE=1.0
PIPER_VOICE_LICENSE_APPROVED=true
```

Set `PIPER_VOICE_LICENSE_APPROVED=true` only after checking the specific voice model card for your intended use. `PIPER_LENGTH_SCALE` below 1 speaks faster; above 1 speaks slower. FFmpeg applies only modest additional time adjustment to fit a six-minute target; extreme speed changes fail the job.

The doctor reports the executable, model file, model card, and license attestation separately. The narration stage refuses to run if any is missing. Voice binaries and cards are excluded from Git.
