##### Configuring Zero Data Retention (ZDR) on Vertex AI

> [!NOTE]
> Google Cloud rebranded **Vertex AI** to **Gemini Enterprise Agent Platform** (keeping underlying endpoints such as `aiplatform.googleapis.com` and ERBoard's `--vertex-ai` flag compatible). Terms and product features change over time; the official Google Cloud documentation on [Gemini Enterprise Agent Platform and Zero Data Retention](https://docs.cloud.google.com/gemini-enterprise-agent-platform/resources/zero-data-retention) is authoritative. ERBoard cannot verify or configure these settings on your behalf.

By default, Google Cloud does not use customer data to train foundation models under Google Cloud Customer Data Protection terms. However, achieving complete **Zero Data Retention (ZDR)** is a **project-level configuration** that you must perform in Google Cloud:

1. **Use Mode A (project + ADC), a billed project, and an explicit region**: Express keys (`AQ.`) and free tiers make no ZDR claim. Data residency guarantees apply only when you select an explicit regional location (e.g., `us`, `europe-west1`), rather than `global`.
2. **Disable in-memory caching**: Gemini caches inputs and outputs in memory for up to ~24 hours by default. Disable this project-wide using Google Cloud's `cacheConfig` API:
```bash
PROJECT_ID="your-gcp-project-id"
curl -X PATCH \
  -H "Authorization: Bearer $(gcloud auth print-access-token)" \
  -H "Content-Type: application/json" \
  "https://us-central1-aiplatform.googleapis.com/v1/projects/${PROJECT_ID}/cacheConfig" \
  -d "{\"name\": \"projects/${PROJECT_ID}/cacheConfig\", \"disableCache\": true}"

# verify
curl -H "Authorization: Bearer $(gcloud auth print-access-token)" \
  "https://us-central1-aiplatform.googleapis.com/v1/projects/${PROJECT_ID}/cacheConfig"
```
3. **Request the abuse-monitoring (prompt logging) exemption**: Google retains prompts temporarily for abuse monitoring by default. Contact your Google Cloud account team or submit an abuse monitoring exemption request. This generally requires an eligible invoiced billing account. Until granted, prompts may be retained for abuse monitoring.
4. **Avoid features that store data**: Do not enable grounding with Google Search, explicit context caching, Live API session resumption, model tuning/datasets, or Cloud Logging request-response payload logging on your Vertex endpoints. ERBoard does not enable these features; ensure they remain disabled project-wide.
5. **Verify and document**: Check and document your project settings (`cacheConfig` output, logging exclusions, explicit region) for compliance auditing. ERBoard cannot inspect or enforce project-level GCP policies.
