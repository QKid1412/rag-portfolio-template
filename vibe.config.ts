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
  ],
  env: {
    backend: {
      ADMIN_COOKIE_SECURE: "true",
      // No CORS_ORIGINS: the app allows its own address, which Render
      // provides as RENDER_EXTERNAL_URL. Set CORS_ORIGINS only for a custom
      // domain. ("{{backend.url}}" can't be used: vibe-deploy can't fill it
      // while creating the service, and Render refuses an empty value.)
      // Render's load balancer is the only way in, so trusting its
      // X-Forwarded-For keeps rate limits per visitor.
      FORWARDED_ALLOW_IPS: "*",
      // Site-wide paid AI calls per UTC day from visitors; past it the free
      // local processor answers. The OpenAI project's hard limit backs it up.
      AI_DAILY_LIMIT: "300",
    },
  },
  // scripts/verify.py contains a fake, key-shaped probe string that it sets and
  // clears to prove real keys are never echoed back. It is not a secret.
  privacy: { allow: ["scripts/verify.py"] },
};
