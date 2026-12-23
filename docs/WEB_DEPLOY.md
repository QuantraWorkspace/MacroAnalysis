# Macro Terminal web deploy (`macro.finhubkh.com`)

## Stack
- **GCP project:** `project-ea5b541d-4e8a-4905-be8` (FinhubKH)
- **Cloud Run:** `macro-terminal` in `asia-southeast1`
- **Cloudflare:** Worker `macro-finhubkh-proxy` on Freecodekh account, custom domain `macro.finhubkh.com`
- **Auth:** shared site password (`MACRO_SITE_PASSWORD` in Secret Manager)

## Redeploy
```bash
# Optional: export MACRO_SITE_PASSWORD=... to keep the existing password when creating secrets
bash scripts/deploy_gcp.sh
```

This builds the UI, pushes the container, updates Cloud Run secrets/env, and redeploys the Cloudflare Worker proxy.

## Secrets
| Secret | Env var |
|---|---|
| `macro-site-password` | `MACRO_SITE_PASSWORD` |
| `macro-session-secret` | `MACRO_SESSION_SECRET` |
| `macro-csrf-secret` | `MACRO_CSRF_SECRET` |
| `gemini-api-key` | `GEMINI_API_KEY` |

## Notes
- Cloud Build must upload `web/index.html`, `current.json`, and `data/quantra.db` (see `.gcloudignore`).
- Google Cloud Run domain mapping for `finhubkh.com` is not used; Cloudflare Workers custom domain proxies to the `*.run.app` URL.
