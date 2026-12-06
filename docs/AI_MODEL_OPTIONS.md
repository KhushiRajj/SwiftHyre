# Model options for SwiftHyre interviews

Reviewed December 2, 2026. Model names, prices, quotas, and regional availability change; check the linked provider pages before enabling a production integration.

## Recommended setup

| Use | Recommendation | Why |
| --- | --- | --- |
| HR-round questions and evidence summary | Keep the existing OpenAI-compatible Groq integration and use `openai/gpt-oss-120b` as the default; retain a configurable model ID so a smaller hosted model can be evaluated for cost/latency. | GPT-OSS 120B is an open-weight model hosted by Groq, and Groq lists JSON-schema structured output support for it. The code already routes screening and interview tasks through this compatible API. A structured result can be validated before it is shown. |
| Live voice interview | Use Google Gemini Live through the Gemini API or Vertex AI, behind a provider interface and with short-lived scoped credentials or a server-side relay. | Google documents real-time audio sessions and lists current Live models. For candidate data, use a paid/enterprise plan whose terms say submitted content is not used to improve products; do not use a free tier for CV or interview content because the free tier may use content for product improvement. |
| Alternative hosted voice stack | OpenAI Realtime API, using a backend-minted ephemeral client secret or backend relay, with the text interview retained as an accessible alternative. | It supports low-latency speech-to-speech and WebRTC/WebSocket integrations. OpenAI states API data is not used to train by default, but abuse-monitoring retention and any application state still need review. |

“Open-weight” does not mean unrestricted open-source licensing. Review the model license and hosted-provider terms for the intended commercial use. For voice, the speech model itself is a hosted service, not an open-source model.

## Human review requirements

- Model output is an evidence aid for a recruiter, never the hiring decision or an automatic stage transition.
- Evaluate only job-related evidence. Do not score accent, emotion, personality, age, disability, family status, or other protected characteristics.
- Show candidates the AI disclosure and collect consent before sending resume text, answers, or audio to a provider.
- Keep a recruiter-led text route available alongside voice. Do not make voice participation a condition of assessment.
- Store the transcript/result needed for review, not raw audio by default. Provide retention/deletion controls before production use.
- Validate every model response against a strict schema and treat provider errors or malformed output as a retryable failure with no score.

## Current implementation status

The configured Groq-compatible model provider is already used for CV screening and candidate-facing text interviews. The recruiter-led HR-round question generation and evidence evaluation now use the same provider interface. The optional candidate voice path uses Gemini Live for the conversation and the configured Groq-compatible model for transcript evaluation. These model-generated summaries remain advisory.

The live voice path now requests a short-lived Gemini token from the backend after explicit candidate consent, streams audio from the browser, and submits a transcript for recruiter review. It still needs browser/provider smoke testing, interruption/reconnect handling, and production privacy configuration. No real voice provider call has been made from this repository.

## References

- Groq [supported models](https://console.groq.com/docs/models), [GPT-OSS 120B model page](https://console.groq.com/docs/model/openai/gpt-oss-120b), and [structured outputs](https://console.groq.com/docs/structured-outputs).
- Google [Gemini Live API overview](https://ai.google.dev/gemini-api/docs/live) and [Gemini API pricing and data-use tiers](https://ai.google.dev/gemini-api/docs/pricing).
- OpenAI [audio and voice guide](https://developers.openai.com/api/docs/guides/audio), [Realtime sessions](https://developers.openai.com/api/reference/resources/realtime/subresources/sessions/methods/create), and [API data controls](https://developers.openai.com/api/docs/guides/your-data).
