import type { CookieOptions, Response } from "express";
import { env } from "../config/env";

export const REFRESH_TOKEN_COOKIE_NAME = "refreshToken";

// Scoped to the auth routes (COOKIE_PATH, /auth by default) since it's only
// ever needed by the refresh/logout endpoints — no reason to hand it to every
// route on the API.
//
// sameSite comes from COOKIE_SAMESITE (see config/env.ts for when to use
// which). Browsers reject SameSite=None without Secure, so "none" forces it.
const baseCookieOptions: CookieOptions = {
  httpOnly: true,
  secure: env.NODE_ENV === "production" || env.COOKIE_SAMESITE === "none",
  sameSite: env.COOKIE_SAMESITE,
  path: env.COOKIE_PATH,
};

export function setRefreshTokenCookie(res: Response, refreshToken: string, expiresAt: Date): void {
  res.cookie(REFRESH_TOKEN_COOKIE_NAME, refreshToken, { ...baseCookieOptions, expires: expiresAt });
}

export function clearRefreshTokenCookie(res: Response): void {
  res.clearCookie(REFRESH_TOKEN_COOKIE_NAME, baseCookieOptions);
}
