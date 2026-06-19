import { create } from "zustand";
import type { AuthUser } from "@/lib/authUser";
import { beginZkLogin, completeZkLogin, formatSuiAddress } from "@/lib/zklogin";
import type { SuiNetwork } from "@/lib/suiNetwork";

interface AuthState {
  user: AuthUser | null;
  token: string | null;
  isAuthenticated: boolean;
  isHydratingAuth: boolean;
  login: () => Promise<void>;
  logout: () => void;
  bootstrapSession: () => Promise<void>;
  handleAuthCallback: (idToken: string) => Promise<void>;
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  token: localStorage.getItem("session_token"),
  isAuthenticated: false,
  isHydratingAuth: true,

  login: async () => {
    const network = (localStorage.getItem('sui_network') || 'devnet') as SuiNetwork;
    await beginZkLogin(network);
  },

  handleAuthCallback: async (idToken: string) => {
    const result = await completeZkLogin(idToken);
    localStorage.setItem("session_token", result.sessionToken);
    const username = result.oauthEmail.split("@")[0] || "user";
    set({
      token: result.sessionToken,
      isAuthenticated: true,
      user: {
        id: result.oauthEmail,
        username,
        displayName: formatSuiAddress(result.suiAddress),
        email: result.oauthEmail,
        role: "user",
        is_superuser: false,
        permissions: [],
        roles: ["user"],
        default_workspace_id: null,
        oauthProvider: result.oauthProvider,
        suiAddress: result.suiAddress,
      },
    });
  },

  logout: () => {
    localStorage.removeItem("session_token");
    set({ user: null, token: null, isAuthenticated: false });
  },

  bootstrapSession: async () => {
    const token = localStorage.getItem("session_token");
    if (!token) {
      set({ isHydratingAuth: false });
      return;
    }
    try {
      const resp = await fetch("/api/v1/zklogin/me", {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (resp.ok) {
        const data = await resp.json();
        const email = data.email || "";
        const storedSuiAddress = localStorage.getItem("sui_address") || "";
        const username = email.split("@")[0] || "user";
        set({
          user: {
            id: email,
            username,
            displayName: formatSuiAddress(storedSuiAddress) || username,
            email,
            role: "user",
            is_superuser: false,
            permissions: [],
            roles: ["user"],
            default_workspace_id: null,
            oauthProvider: data.oauth_provider,
            suiAddress: storedSuiAddress || data.sui_address,
          },
          token,
          isAuthenticated: true,
          isHydratingAuth: false,
        });
        return;
      }
    } catch {
      /* token expired */
    }
    localStorage.removeItem("session_token");
    set({
      user: null,
      token: null,
      isAuthenticated: false,
      isHydratingAuth: false,
    });
  },
}));
