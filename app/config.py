"""Central settings — every module imports from here, never reads .env directly.

Mirrors the clinic-chatbot config pattern (pydantic-settings) so the two
codebases feel the same.
"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ── Providers / keys ────────────────────────────────────
    GROQ_API_KEY: str = ""
    DEEPGRAM_API_KEY: str = ""
    ELEVENLABS_API_KEY: str = ""

    STT_MODEL: str = "whisper-large-v3-turbo"
    LLM_MODEL: str = "llama-3.1-8b-instant"
    TTS_MODEL: str = "aura-2-thalia-en"

    # ElevenLabs (used for Urdu output via the routing TTS)
    ELEVENLABS_MODEL: str = "eleven_multilingual_v2"
    ELEVENLABS_VOICE_ID: str = "21m00Tcm4TlvDq8ikWAM"  # public "Rachel"

    STT_PROVIDER: str = "groq"
    LLM_PROVIDER: str = "groq"
    # "router" = ElevenLabs for ALL languages, Deepgram only as fallback when
    # ElevenLabs is unconfigured/down (recommended — one consistent voice).
    # Also: "deepgram" | "elevenlabs" to pin a single vendor.
    TTS_PROVIDER: str = "router"

    # ── WhatsApp (Meta Cloud API) ───────────────────────────
    META_PHONE_NUMBER_ID: str = ""
    META_ACCESS_TOKEN: str = ""
    META_VERIFY_TOKEN: str = "vis_verify"
    # App Secret from Meta → App Settings → Basic. When set, every incoming
    # webhook POST is HMAC-verified (X-Hub-Signature-256); blank → skip (demo).
    META_APP_SECRET: str = ""
    WHATSAPP_SYSTEM_PROMPT: str = ""        # persona for WA bot; blank → DEFAULT_SYSTEM_PROMPT

    # Languages that get a VOICE-NOTE reply; every other language replies as text.
    # ElevenLabs multilingual is the primary voice, so Urdu voice notes are on
    # by default. Trim to "en" if ELEVENLABS_API_KEY is not set (Deepgram's
    # English voice mispronounces Urdu).
    WHATSAPP_VOICE_LANGS: str = "en,ur,ur-roman"

    # ── Memory ──────────────────────────────────────────────
    SESSION_TTL_SECONDS: int = 3600         # forget a sender after this idle time
    # Max conversation messages (user+assistant) carried into each LLM call.
    # Applied in the pipeline so REST callers can't blow up the context window.
    MAX_HISTORY_MESSAGES: int = 20

    # ── LiveKit (real-time phone/voice agent) ───────────────
    LIVEKIT_URL: str = ""                    # wss://<your-project>.livekit.cloud
    LIVEKIT_API_KEY: str = ""
    LIVEKIT_API_SECRET: str = ""

    # ── Service ─────────────────────────────────────────────
    # "production" enforces secure config at startup (API_KEY set, webhook
    # signature secret set when WhatsApp is configured). Anything else = dev.
    ENV: str = "development"
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"
    LOG_LEVEL: str = "INFO"                   # DEBUG | INFO | WARNING | ERROR
    # Upload / media-download cap. WhatsApp's own audio limit is 16 MB.
    MAX_AUDIO_BYTES: int = 16 * 1024 * 1024
    # Requests per minute per client IP on /voice/* (0 = disabled).
    RATE_LIMIT_PER_MINUTE: int = 60
    # Messages per minute per WhatsApp sender (0 = disabled).
    WHATSAPP_RATE_LIMIT_PER_MINUTE: int = 20
    # Max webhook messages processed concurrently (STT→LLM→TTS chains).
    MAX_CONCURRENT_JOBS: int = 8
    # Redis (e.g. redis://localhost:6379/0). When set, sessions + message
    # de-dup live in Redis so multiple workers/replicas behave correctly.
    REDIS_URL: str = ""
    # Shared secret for the REST surface. Blank → endpoints are OPEN (so the
    # built-in /demo works). When set, /voice/* requires header X-API-Key.
    API_KEY: str = ""
    DEFAULT_SYSTEM_PROMPT: str = (
        "You are a helpful, concise voice assistant. Keep replies under 35 "
        "words, spoken plainly with no markdown."
    )

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def whatsapp_voice_langs(self) -> set[str]:
        return {x.strip() for x in self.WHATSAPP_VOICE_LANGS.split(",") if x.strip()}

    @property
    def is_production(self) -> bool:
        return self.ENV.strip().lower() == "production"

    def validate_for_production(self) -> None:
        """Refuse to boot in production with demo-mode security gaps."""
        if not self.is_production:
            return
        problems = []
        if not self.API_KEY:
            problems.append("API_KEY is blank — /voice/* would be open to the internet")
        if (self.META_ACCESS_TOKEN or self.META_PHONE_NUMBER_ID) and not self.META_APP_SECRET:
            problems.append(
                "META_APP_SECRET is blank — WhatsApp webhook signatures would not be verified"
            )
        if self.TTS_PROVIDER in ("elevenlabs", "router") and not self.ELEVENLABS_API_KEY:
            problems.append(
                "ELEVENLABS_API_KEY is blank — outbound voice would fall back to "
                "Deepgram's robotic English voice (set the key or TTS_PROVIDER=deepgram)"
            )
        if problems:
            raise RuntimeError(
                "ENV=production but config is unsafe:\n  - " + "\n  - ".join(problems)
            )


settings = Settings()
