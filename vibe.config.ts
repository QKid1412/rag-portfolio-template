// Deployment settings for vibe-deploy: one Docker service on Render's free
// plan. See deployment-guide.md → "Deploying with vibe-deploy".
// Before the first deploy, set projectName and github.repository to yours.
// Only secret NAMES live here; values are kept in the OS keychain
// (`vibe-deploy secrets set <KEY>`).
export default {
  projectName: "my-portfolio",
  services: { github: true },
  github: { repository: "YOUR-GITHUB-USER/YOUR-REPOSITORY" },
  // No separate website host: the FastAPI service serves the frontend too.
  deployment: { provider: "none" },
  backend: {
    provider: "render",
    render: {
      runtime: "docker",
      // No dockerCommand: the image already listens on Render's $PORT.
      // Readiness: 503 when nothing can be answered, so a broken deploy never goes live.
      healthCheckPath: "/api/v1/health",
      // vibe-deploy cannot pass Docker build args, so Render builds the light
      // image, which needs OPENAI_API_KEY below.
      //
      // FREE PLAN: no persistent disk. The service sleeps after 15 idle
      // minutes, and every sleep, restart, or deploy wipes what was added in
      // the console: documents, search index, edits, avatar, question log.
      // Only the seed in config/ survives. For content that stays, use
      //   plan: "starter",
      //   disk: { name: "data", mountPath: "/app/backend/data", sizeGB: 1 },
      plan: "free",
      // Embedded Chroma and JSON files: never more than one instance.
      numInstances: 1,
    },
  },
  secrets: [
    { key: "ADMIN_API_KEY", app: "backend", description: "Owner console password. Use a long random value." },
    { key: "PROGRESS_SECRET", app: "backend", description: "Signs visitor progress. Changing it later resets everyone's unlocked levels." },
    { key: "OPENAI_API_KEY", app: "backend", url: "https://platform.openai.com/api-keys" },
    // Other AI providers, all optional (README → "AI providers"). Anthropic
    // has no embeddings, so the light build still needs OPENAI_API_KEY or
    // GEMINI_API_KEY for search. To run on Gemini alone, mark OPENAI_API_KEY
    // optional too. Non-secret choices (AI_PROVIDER, OPENAI_COMPATIBLE_BASE_URL,
    // models) belong in env.backend below.
    { key: "ANTHROPIC_API_KEY", app: "backend", optional: true, url: "https://console.anthropic.com/settings/keys", description: "Claude for answers (no embeddings)." },
    { key: "GEMINI_API_KEY", app: "backend", optional: true, url: "https://aistudio.google.com/apikey", description: "Gemini for answers and embeddings." },
    { key: "OPENAI_COMPATIBLE_API_KEY", app: "backend", optional: true, description: "Key for the API at OPENAI_COMPATIBLE_BASE_URL." },
    // Optional: Neon and R2 together keep everything on a host without a disk.
    // Neon's pooled connection string (host contains "-pooler"). Keeps the
    // portfolio's data across free-plan restarts. See deployment-guide.md →
    // "Database (Neon)". Validate on a Neon test branch first.
    { key: "DATABASE_URL", app: "backend", optional: true, url: "https://console.neon.tech", description: "Neon pooled connection string for the production branch." },
    // A private Cloudflare R2 bucket for uploaded originals and the avatar.
    // See deployment-guide.md → "File storage (Cloudflare R2)". Use a token
    // limited to the production bucket; test with a separate bucket first.
    { key: "R2_ACCOUNT_ID", app: "backend", optional: true, url: "https://dash.cloudflare.com/?to=/:account/r2", description: "Cloudflare account id (R2 overview page)." },
    { key: "R2_ACCESS_KEY_ID", app: "backend", optional: true, description: "R2 API token access key id (Object Read & Write, one bucket)." },
    { key: "R2_SECRET_ACCESS_KEY", app: "backend", optional: true, description: "R2 API token secret." },
    { key: "R2_BUCKET_NAME", app: "backend", optional: true, description: "The private production bucket's name." },
  ],
  env: {
    backend: {
      ADMIN_COOKIE_SECURE: "true",
      // No CORS_ORIGINS: the app allows its own address, which Render
      // provides as RENDER_EXTERNAL_URL. Set CORS_ORIGINS only for a custom
      // domain. ("{{backend.url}}" can't be used: vibe-deploy can't fill it
      // while creating the service, and Render refuses an empty value.)
      // No SITE_URL either: the address search engines are given is also
      // RENDER_EXTERNAL_URL. Set SITE_URL for a custom domain.
      // Render's load balancer is the only way in. It adds to a visitor's
      // own X-Forwarded-For instead of replacing it, so the app takes the
      // address from CF-Connecting-IP there (CLIENT_IP_HEADER's default).
      FORWARDED_ALLOW_IPS: "*",
      // The most paid AI calls per UTC day from visitors, whatever the console
      // says (its own number starts at 100). The OpenAI project's hard limit
      // backs it up.
      AI_DAILY_LIMIT: "300",
    },
  },
  // scripts/verify.py contains a fake, key-shaped probe string that it sets and
  // clears to prove real keys are never echoed back. It is not a secret.
  privacy: { allow: ["scripts/verify.py"] },
};
