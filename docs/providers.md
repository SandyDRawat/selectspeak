# Cloud providers

Local voices are free and private. Cloud voices can sound more expressive and need no download, but you pay per character and the text you read is sent to the provider. selectspeak supports both. You bring your own API key.

## Quick start

```bash
selectspeak providers            # list built-in providers and whether each has a key
selectspeak key set elevenlabs   # paste the key at the prompt; it goes into your OS keychain
selectspeak run                  # the provider now appears in the panel's Engine list
```

Keys are stored in the macOS Keychain, Windows Credential Manager, or the Secret Service on Linux. They are never written to the config file or logs. Each provider also reads an environment variable, which is useful on Linux without a keyring. `selectspeak key delete <provider>` removes a stored key.

A built-in provider only appears once it has a key, so providers you don't use stay out of the way.

## Built-in providers

Prices are list prices per million characters as of October 2026, taken from each provider's pricing page. They change often, so check before you rely on them. A long book chapter is about 50,000 characters.

| Provider | Key variable | Default model / voice | Approx. $ per 1M chars | Free tier |
|---|---|---|---|---|
| `azure` | `AZURE_SPEECH_KEY` | Neural voices, `en-US-AvaMultilingualNeural` | ~15 | 0.5M chars per month |
| `google` | `GOOGLE_TTS_API_KEY` | `en-US-Chirp3-HD-Charon` (Chirp 3 HD ~30; Neural2 ~16; Standard ~4) | 4–30 | 1M or more per month |
| `gemini` | `GEMINI_API_KEY` | `gemini-3.8-flash-lite-tts`, voice `Kore` | ~10, about 20 from Jan 2027 | yes |
| `deepgram` | `DEEPGRAM_API_KEY` | `aura-2-thalia-en` | 30 (Aura-1: 15) | $200 credit |
| `cartesia` | `CARTESIA_API_KEY` | `sonic-3.6` | ~40–65 | 20K credits per month |
| `elevenlabs` | `ELEVENLABS_API_KEY` | `eleven_flash_v2_5` | 40 (other models 80) | 10–20K per month |
| `openai` | `OPENAI_API_KEY` | `gpt-4o-mini-tts`, voice `marin` | ~15–17 | none |

Recommendations:

- **Cheapest good quality**: Azure Neural or Google Neural2, both with a generous free tier. If you stay inside it, reading is free.
- **Best quality per dollar**: Gemini Flash TTS or Google Chirp 3 HD.
- **Most natural and expressive**: ElevenLabs, at the highest price.
- **OpenAI** has announced that its `tts-1`, `tts-1-hd` and `gpt-4o-mini-tts` speech models shut down on 6 January 2027. The preset stays because many other services copy OpenAI's API (see below).

Other cheap services, such as Inworld, Fish Audio, Groq and Rime, work as custom providers; see below.

### Per-provider notes

- **Azure** keys belong to a region. Set yours if it is not `eastus`:
  ```toml
  [providers.azure]
  vars = { region = "westeurope" }
  ```
- **Google Cloud**: create an API key in the Google Cloud console with the Text-to-Speech API enabled. Change language with `vars = { language = "en-GB" }`.
- **Gemini**: the key comes from Google AI Studio. Switch models with `vars = { model = "gemini-3.8-flash-tts" }`. The request format for the 3.8 models isn't documented for this endpoint any more and has not been checked against the live API.
- **ElevenLabs / Cartesia / Deepgram / Azure / Google** fetch your voice list from the provider when selectspeak starts. Voices you create or clone in your account appear automatically.

## How speed and cost work

Each sentence is requested once, at normal pace. selectspeak speeds it up locally without changing pitch. Changing speed, pausing and re-reading the same sentence don't trigger new paid requests, because the last 128 sentences are cached in memory. To use the provider's own speed control instead, set `native_speed = true` and `speed_range` (see the reference below).

Failed requests are retried twice for rate limits (HTTP 429) and server errors. Other errors appear in the panel's status line with the provider's message.

## Changing a built-in provider

Any key you set under `[providers.<name>]` overrides the preset; tables such as `vars` and `headers` are merged:

```toml
[providers.elevenlabs]
vars = { model = "eleven_multilingual_v2" }
default_voice = "21m00Tcm4TlvDq8ikWAM"

[providers.openai]
enabled = false        # hide it even though a key exists
```

## Adding your own provider

### Services that copy OpenAI's API

Many services and self-hosted servers accept OpenAI's `/v1/audio/speech` request. Reuse the preset and change the address:

```toml
[providers.groq]
preset = "openai"
label = "Groq Orpheus"
url = "https://api.groq.com/openai/v1/audio/speech"
api_key_env = "GROQ_API_KEY"
vars = { model = "canopylabs/orpheus-v1-english" }
voices = ["tara", "leo"]           # example names; check Groq's docs for the current list
body = { response_format = "wav" }
audio_format = "wav"

[providers.local-kokoro]       # e.g. a Kokoro-FastAPI server on your network
preset = "openai"
label = "Kokoro server"
url = "http://192.168.1.20:8880/v1/audio/speech"
needs_key = false
vars = { model = "kokoro" }
voices = ["af_heart", "bf_emma"]
```

Check each service's documentation for its model and voice names.

### Any HTTP API

Describe the request and where the audio comes back:

```toml
[providers.acme]
label = "Acme Voice"
url = "https://api.acme.example/v2/tts"
headers = { Authorization = "Bearer {api_key}" }
body = { text = "{text}", voice_id = "{voice}", format = "pcm_24000" }
audio_format = "pcm16"          # raw 16-bit mono
sample_rate = 24000
voices = [{ id = "v_123", label = "Narrator" }]
api_key_env = "ACME_API_KEY"
```

If the provider returns JSON with base64 audio, add `response = "json"` and `audio_path = "result.audio"`, a dotted path where numbers index into lists. If it only returns MP3 or Ogg, set `audio_format = "mp3"` and install [ffmpeg](https://ffmpeg.org).

Then run `selectspeak key set acme` and restart.

### Reference

| Key | Meaning |
|---|---|
| `label` | Name shown in the panel |
| `preset` | Built-in preset to start from (defaults to the provider's own name) |
| `url` | Request URL. Placeholders inside it are URL-encoded |
| `method` | HTTP method, default `POST` |
| `headers` | Request headers |
| `query` | Query-string parameters |
| `body` | JSON body. Strings may contain placeholders; a string that is only `"{speed}"` stays a number |
| `body_template` | Raw body instead of JSON, e.g. SSML; set `content_type` |
| `escape` | `"xml"` to escape inserted text for SSML bodies |
| `response` | `"audio"` (default) or `"json"` |
| `audio_path` | Dotted path to base64 audio when `response = "json"` |
| `audio_format` | `wav`, `pcm16`, or a compressed format such as `mp3` (needs ffmpeg). A WAV header is detected automatically |
| `sample_rate` | Sample rate for `pcm16` |
| `voices` | Static voice list: ids, or `{ id, label }` tables |
| `voices_url`, `voices_query`, `voices_path` | Fetch the voice list (GET, same headers) and where the list is in the reply |
| `voice_id_field`, `voice_label_field` | Fields of each listed voice; dotted paths allowed |
| `voices_filter` | `{ field = "Locale", prefix = "en-" }` keeps only matching voices |
| `default_voice` | Voice to select first |
| `api_key_env` | Environment variable that can hold the key |
| `needs_key` | `false` for services without authentication |
| `vars` | Extra placeholders, e.g. `{ model = "...", region = "..." }` |
| `native_speed`, `speed_range` | Send `{speed}` to the provider, clamped to `[min, max]`, instead of speeding up locally |
| `enabled` | `false` hides the provider |

Placeholders: `{text}`, `{voice}`, `{speed}`, `{api_key}`, and every key in `vars`.

Amazon Polly is not supported yet, because its requests need AWS request signing rather than a simple key. Contributions are welcome.
