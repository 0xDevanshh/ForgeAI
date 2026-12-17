import { toast } from "sonner";
import { apiClient, normalizeApiError } from "@/lib/api-client";

/**
 * Sends the browser to GitHub's consent screen to link the account.
 *
 * Two steps on purpose: an authenticated API call (Bearer token, like every
 * other request) fetches the consent URL, then the page navigates to it. A
 * direct navigation to the API can't carry the in-memory access token, and the
 * refresh cookie isn't a reliable fallback once the web app and API are on
 * different sites — browsers may refuse to store or send it.
 */
export async function startGithubConnect(): Promise<void> {
  try {
    const { data } = await apiClient.post<{ url: string }>("/auth/github/connect");
    window.location.assign(data.url);
  } catch (err) {
    toast.error(`Couldn't start GitHub connection. ${normalizeApiError(err).message}`);
  }
}

export async function disconnectGithub(): Promise<void> {
  await apiClient.post("/auth/github/disconnect");
}
