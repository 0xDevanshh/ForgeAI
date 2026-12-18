import "dotenv/config";
import { z } from "zod";

const rawEnvSchema = z.object({
  NODE_ENV: z.enum(["development", "production", "test"]).default("development"),
  NODE_BACKEND_PORT: z.coerce.number().int().positive().optional(),
  PORT: z.coerce.number().int().positive().optional(),
  DATABASE_URL: z.string().url("DATABASE_URL must be a valid Postgres connection string"),
  REDIS_URL: z.string().url("REDIS_URL must be a valid Redis connection string"),
  JWT_SECRET: z.string().min(16, "JWT_SECRET must be at least 16 characters"),
  INTERNAL_SERVICE_SECRET: z
    .string()
    .min(16, "INTERNAL_SERVICE_SECRET must be at least 16 characters"),
  AI_SERVICE_URL: z.string().url("AI_SERVICE_URL must be a valid URL"),
  ALLOWED_ORIGINS: z
    .string()
    .min(1, "ALLOWED_ORIGINS must be a comma-separated list of allowed origins (no wildcard)"),
  GITHUB_CLIENT_ID: z.string().min(1, "GITHUB_CLIENT_ID is required"),
  GITHUB_CLIENT_SECRET: z.string().min(1, "GITHUB_CLIENT_SECRET is required"),
  GITHUB_CALLBACK_URL: z
    .string()
    .url("GITHUB_CALLBACK_URL must be a valid URL")
    .describe("Must exactly match the callback URL registered on the GitHub OAuth App"),
  FRONTEND_URL: z.string().url("FRONTEND_URL must be a valid URL"),
  // SameSite for the refresh-token cookie. "strict" is right when the web app
  // and API share a site (localhost, or app.example.com + api.example.com).
  // When they are different sites — e.g. two *.onrender.com subdomains, which
  // the public suffix list makes separate sites — browsers drop a strict/lax
  // cookie set by a cross-site request, so use "none" there. "none" is always
  // sent with Secure (HTTPS only); CORS (middleware/security.ts) still rejects
  // requests from origins outside ALLOWED_ORIGINS.
  COOKIE_SAMESITE: z.enum(["strict", "lax", "none"]).default("strict"),
  // Path the refresh cookie is scoped to, as the BROWSER sees it. Direct
  // calls hit /auth/*; behind the web app's /api proxy they hit /api/auth/*.
  COOKIE_PATH: z.string().startsWith("/").default("/auth"),
  ENCRYPTION_KEY: z
    .string()
    .min(1, "ENCRYPTION_KEY is required")
    .refine(
      (value) => Buffer.from(value, "base64").length === 32,
      "ENCRYPTION_KEY must be a base64-encoded 32-byte key (generate with `openssl rand -base64 32`)",
    ),
});

const envSchema = rawEnvSchema.transform((data) => ({
  ...data,
  PORT: data.NODE_BACKEND_PORT ?? data.PORT ?? 4000,
  ALLOWED_ORIGINS: data.ALLOWED_ORIGINS.split(",")
    .map((origin) => origin.trim())
    .filter(Boolean),
}));

export type Env = z.infer<typeof envSchema>;

function loadEnv(): Env {
  const parsed = envSchema.safeParse(process.env);

  if (!parsed.success) {
    console.error("Invalid environment configuration — refusing to start:");
    for (const issue of parsed.error.issues) {
      const path = issue.path.join(".") || "(root)";
      console.error(`  - ${path}: ${issue.message}`);
    }
    process.exit(1);
  }

  return parsed.data;
}

export const env = loadEnv();
