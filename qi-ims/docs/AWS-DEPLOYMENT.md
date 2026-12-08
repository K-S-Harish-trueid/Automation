# AWS / EC2 deployment plan (later; not done yet)

Status on 8 Dec 2026: the app runs on the laptop. The EC2 GPU server (3.6.184.206) did not answer on port 22; the
user needs to say whether it is stopped or its security group allows another IP. Nothing has been deployed.

## Shape

One EC2 GPU instance running one FastAPI process (the same code), with Nuqta served by vLLM on the same machine.
No Docker, queues or microservices are needed for one shop; SQLite stays the temporary store and the RMS stays the
system of record.

```
 receivers' tablets ──HTTPS──► Caddy or nginx (TLS, basic auth or SSO until Qi has login)
                                  │
                                  ▼
                         uvicorn qi.main:app  (127.0.0.1:8800, systemd service)
                                  │  QI_NUQTA_BACKEND=http
                                  ▼
                         vLLM serving Nuqta-Arabic-OCR-0.8B (127.0.0.1:8601, systemd service)
                         detection / SigLIP2 / Whisper in-process on CUDA (QI_DEVICE=cuda)
```

## Steps

1. Instance: a single NVIDIA GPU with 16–24 GB (for example g5.xlarge or g6.xlarge); Ubuntu 22.04/24.04 with the
   NVIDIA driver; 100 GB gp3 EBS volume for models and `data/`.
2. Security group: 443 from the shop's IP range only; 22 from the admin IP only. Port 8800 is never opened.
3. Copy `qi-ims` (git), install `backend/requirements.txt` and `requirements-ai.txt` with CUDA torch, and copy the
   models into `/opt/qi/Models` (`QI_MODELS_DIR`). Build the frontend once (`npm ci && npm run build`).
4. `.env`: `QI_DEVICE=cuda`, `QI_NUQTA_BACKEND=http`, `QI_NUQTA_URL=http://127.0.0.1:8601`,
   `QI_DATA_DIR=/opt/qi/data`, `QI_RMS_MODE=http`, `QI_RMS_URL`, `QI_RMS_TOKEN` (from AWS Secrets Manager or SSM
   Parameter Store, written at boot; never committed).
5. systemd units for vLLM and uvicorn (`Restart=always`); reverse proxy with TLS in front.
6. **Before exposing it beyond one network, switch on login.** The `users` table exists; the API currently trusts
   the `X-Qi-User` header, which is fine only on a trusted LAN.
7. Backups: nightly `sqlite3 qi.sqlite3 ".backup …"` plus `data/uploads` to S3 (versioned bucket, lifecycle rule),
   and EBS snapshots. Test a restore once.
8. Monitoring: CloudWatch agent for CPU/RAM/disk; GPU via `nvidia-smi` metrics; Qi already records per-run timings
   in `ai_runs` (Reports page).

## When one machine is not enough

Several shops writing at the same time is the point to move from SQLite to a server database and to split OCR onto
its own GPU host. Until then, one process with the runtime's per-accelerator queue is simpler and safer.
