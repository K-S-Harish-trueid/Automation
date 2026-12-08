# Model setup (laptop: Intel Core Ultra 7 258V, Arc 140V GPU, NPU, 32 GB RAM, Windows)

The server starts without any model. Each AI service shows its state in **AI model settings**; a missing model is
"Not available" with the reason, and the related button answers with that reason. Nothing is simulated.

Models are looked up in `QI_MODELS_DIR` (default: the `Models` folder two levels above `qi-ims`, as on the laptop)
unless a path is set explicitly in `.env` (see `.env.example`).

| Service | Model (folder name looked for) | Runs on | Setting to override |
|---|---|---|---|
| Receipt reader | `Nuqta-Arabic-OCR-0.8B` | Arc GPU, in a worker process using `runtime/nuqta-xpu` (torch-XPU) | `QI_NUQTA_PATH`, `QI_NUQTA_PYTHON`, `QI_NUQTA_BACKEND` |
| Detection | `IDEA-Research/grounding-dino-tiny` (Hugging Face cache; `Models/.hf-cache` is used as `HF_HOME` when present) | CPU | `QI_DETECTOR_PATH` |
| Identification + quality | `siglip2-base-patch16-224` (or `siglip2-large-patch16-384`); NPU IR at `Models/openvino/siglip2-vision.xml` | NPU (OpenVINO), CPU fallback | `QI_SIGLIP_PATH`, `QI_SIGLIP_DEVICE` |
| Quality second opinion | `Qwen3-VL-2B-Instruct-int4-ov` | Arc GPU (OpenVINO GenAI) | `QI_VLM_PATH`, `QI_VLM_DEVICE` |
| Voice | faster-whisper `small.en` (found in the Hugging Face cache as `models--Systran--faster-whisper-small.en`) | CPU int8 | `QI_WHISPER_MODEL` |
| Freshness classifier (optional) | saved logistic regression on SigLIP2 embeddings (`.joblib`) | CPU | `QI_FRESHNESS_HEAD` — **not fitted yet; ask the user first** |

## Steps

1. Python 3.12: `python -m pip install -r backend\requirements.txt -r backend\requirements-ai.txt`
2. Put `runtime\nuqta-xpu` (the working torch-XPU environment, 3.7 GB, not in git) inside `qi-ims`.
3. Check the folders above exist in `QI_MODELS_DIR`.
4. `Start-Qi.cmd`, open **AI model settings**: each service should show "Ready (loads on first use)". Press
   **Load now** to load one and see its measured load time.
5. Run the demo delivery and press **Analyse photo**; timings of real runs appear in AI settings and Reports.

## Moving to a CUDA server (EC2) later

`QI_DEVICE=cuda`; detection, SigLIP2 and Whisper then run in torch on CUDA. Nuqta can run under vLLM:
`QI_NUQTA_BACKEND=http`, `QI_NUQTA_URL=http://127.0.0.1:8601`. The runtime checks real free GPU memory with
`nvidia-smi` before loading.
