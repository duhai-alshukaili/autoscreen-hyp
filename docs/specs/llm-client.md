# The local model client

One module, `src/autoscreen/llm/client.py`, is the only code that talks to Ollama. It offers two functions: `read_text(image)` returns a plain transcription, and `read_fields(prompt, schema, image=None)` returns a validated Pydantic model. Both return a typed failure when something goes wrong.

## Requests

- Native Ollama endpoint `POST {base_url}/api/chat`, with images as base64 strings in the message's `images` list. `base_url` comes from `config/settings.yaml` (default `http://192.168.0.161:11434`).
- For `read_fields`, `format` is the JSON schema from `Model.model_json_schema()`. Include the same schema in the prompt text, as the Ollama documentation suggests. For `read_text`, send no `format`.
- `stream: false`; options `temperature: 0`, fixed `seed`, explicit `num_ctx` (default 8192, sized for the 8 GB GPU) and `num_predict`. Never rely on the server's default context, which can be as low as 4,096 tokens and may cut off a page image.
- Send `truncate: false` and `shift: false`. Without them, Ollama 0.40.16 dropped more than half of a text that did not fit `num_ctx` and answered as if it had read all of it. With them it refuses the request, which becomes a model error.
- Read `/api/show` once per model. Stop with a clear message if a reader or the transcriber lacks the `vision` capability. If a model lists the `thinking` capability, send `think: false`. Check `/api/version` at startup and stop with a clear message below 0.34.1: earlier versions used a fixed, small image budget for Gemma 4, which makes small text unreadable, and versions before 0.31.2 could ignore the schema when thinking was off.
- Do not send requests through a system HTTP proxy. The server is on the local network.

## Guard: applicant data stays local

At startup, refuse to run if `base_url` does not resolve to a loopback or private address, or if a configured model is an Ollama cloud model (name ends in `cloud`, or `/api/tags` or `/api/show` names a remote host or model). This is a hard stop with no override flag.

## Failures

Each is a typed result that reaches the issues list, never an empty value:

| Failure | How it is detected | Response |
|---|---|---|
| Cut off or looping | `done_reason` is `length` | For the transcriber, follow step 1.4 of `01-first-reading.md`. Otherwise one retry at a smaller image size (`image.retry_long_edge_px`), then `READ_FAILED`. Without an image to shrink, `READ_FAILED` at once |
| Schema ignored | Pydantic validation fails | One retry, then `READ_FAILED` |
| Empty transcription | No text in the answer | As for a cut-off transcription |
| Model error | HTTP error status, a reply that is not a chat answer, or no answer within `timeout_seconds` | One retry, then `READ_FAILED` |
| Server unreachable | Connection refused, dropped or timed out | Stop the run. Finished pages stay cached, so a rerun resumes |

For the transcriber, `read_text` returns a cut-off or empty answer as a failure without retrying. The caller holds the page and makes the native-size retry. The text of a failure names fields and codes, never values from the page.

A field in a `READ_FAILED` page is unknown. It is not the same as "the page does not show this field", which the model reports as a null `raw`.

## Cache and reproducibility

Temperature 0 and a fixed seed reduce variation but do not guarantee identical output across GPUs, Ollama versions or model updates. Reproducibility therefore rests on the cache:

- Store every raw response under `.cache/llm/`, keyed by a hash of: image bytes or input text, model digest (from `/api/tags`), prompt text, schema, options, the truncation settings and attempt number. Without the attempt number, a retry would get the first bad answer back.
- Cut-off answers and answers that ignore the schema are stored too, so a rerun fails in the same way. HTTP errors and timeouts are not stored, so a rerun asks again.
- Rerunning with a warm cache must give identical results and make no model calls. The startup checks still contact the server, because the key needs the model digests.
- Record the model names, digests, Ollama version and prompt versions in the run manifest.

## Order of work

The server has one RTX 4060 with 8 GB, which holds one vision model at a time. Work in rounds, so each model loads once per run:

1. `first_reader` over all pages.
2. `arabic_transcriber` over the pages that take the Arabic route.
3. `arabic_field_reader` over those transcriptions.
4. `second_reader` over all page images. With the default settings this is the same model as round 3, so it stays loaded.

Alternating page by page would reload a model on every call. Send one request at a time. Log progress and time per page, and expect a full round to run unattended.

## Prompts

The prompts are supplied in `config/prompts/`. The two reading prompts carry an id and a version in their first line, which is not sent to the model. `transcribe.txt` is sent exactly as it is, and its hash serves as its version. `_shared_rules.md` is appended to both reading prompts, so the two readers and both routes follow the same rules. Any change to a prompt needs a new version and a new evaluation.

## Tests

Use a fake HTTP server in unit tests. Cover each failure in the table, cache hits, the public-address refusal, the cloud-model refusal, and the version check. Tests that need the real server are marked `@pytest.mark.ollama`, use synthetic fixtures only, and are skipped when the server is unreachable.
