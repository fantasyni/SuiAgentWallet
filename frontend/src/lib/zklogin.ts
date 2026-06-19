import {
  generateNonce,
  generateRandomness,
  getExtendedEphemeralPublicKey,
  jwtToAddress,
  genAddressSeed,
  decodeJwt,
} from '@mysten/sui/zklogin';
import { Ed25519Keypair } from '@mysten/sui/keypairs/ed25519';
import { suiRpcCall } from '@/lib/suiNetwork';
import type { SuiNetwork } from '@/lib/suiNetwork';

const GOOGLE_CLIENT_ID =
  import.meta.env.VITE_GOOGLE_CLIENT_ID || '';
const REDIRECT_URI = `${window.location.origin}/auth/callback`;

// ── localStorage keys ─────────────────────────────────────────────────
const ZK_KEYS = {
  ephemeralSecretKey: 'zklogin:ephemeralSecretKey',
  randomness: 'zklogin:randomness',
  maxEpoch: 'zklogin:maxEpoch',
  jwt: 'zklogin:jwt',
  proofData: 'zklogin:proofData',
  salt: 'zklogin:salt',
  addressSeed: 'zklogin:addressSeed',
  suiAddress: 'sui_address',
  sessionToken: 'session_token',
  network: 'sui_network',
} as const;

// ── helpers ───────────────────────────────────────────────────────────

export function formatSuiAddress(address: string): string {
  if (!address || address.length < 12) return address;
  return `${address.slice(0, 6)}...${address.slice(-4)}`;
}

async function getCurrentEpoch(network: SuiNetwork): Promise<number> {
  const result = await suiRpcCall(network, 'suix_getLatestSuiSystemState', []) as {
    epoch?: string;
  };
  return Number(result?.epoch ?? 0);
}

function getStoredNetwork(): SuiNetwork {
  return (localStorage.getItem(ZK_KEYS.network) || 'devnet') as SuiNetwork;
}

function normalizeProofData(raw: Record<string, unknown>): Record<string, unknown> {
  const proofData = { ...raw };
  console.log('normalizeProofData')
  console.log(proofData)
  if (!proofData['headerBase64'] && proofData['header'] && typeof proofData['header'] === 'object') {
    const hdr = proofData['header'] as Record<string, string>;
    const headerJson = JSON.stringify(hdr);
    proofData['headerBase64'] = btoa(headerJson)
      .replace(/\+/g, '-')
      .replace(/\//g, '_')
      .replace(/=+$/, '');
    delete proofData['header'];
  }
  console.log(proofData)
  return proofData;
}

// ── public API ────────────────────────────────────────────────────────

export interface ZkLoginResult {
  sessionToken: string;
  suiAddress: string;
  oauthEmail: string;
  oauthProvider: string;
}

/**
 * Clear transient zkLogin auth data, matching Sui Wallet's
 * ``deleteAllZkLoginAuthData`` behaviour.
 *
 * Cleared (per-session / ephemeral):
 *   ephemeralSecretKey, randomness, maxEpoch, jwt, proofData
 *
 * Preserved (account identity):
 *   salt, addressSeed, suiAddress, sessionToken, network
 */
export function clearZkLoginSession(): void {
  const ephemeralKeys = [
    ZK_KEYS.ephemeralSecretKey,
    ZK_KEYS.randomness,
    ZK_KEYS.maxEpoch,
    ZK_KEYS.jwt,
    ZK_KEYS.proofData,
  ];
  for (const key of ephemeralKeys) {
    localStorage.removeItem(key);
  }
}

/** Check whether the stored zkLogin session has a usable ephemeral key. */
export async function isSessionExpired(network?: SuiNetwork): Promise<boolean> {
  const maxEpochStr = localStorage.getItem(ZK_KEYS.maxEpoch);
  const jwt = localStorage.getItem(ZK_KEYS.jwt);
  if (!maxEpochStr || !jwt) return true;

  const storedMax = Number(maxEpochStr);
  const net = network ?? getStoredNetwork();
  const currentEpoch = await getCurrentEpoch(net);
  return currentEpoch >= storedMax;
}

/**
 * Silently refresh the zkLogin session using the stored JWT.
 *
 * Returns true if the session is now valid (either was already fresh or
 * was successfully refreshed).  Returns false only when the JWT itself
 * has expired and a full re-login is required.
 */
export async function refreshZkLoginSession(network?: SuiNetwork): Promise<boolean> {
  const jwt = localStorage.getItem(ZK_KEYS.jwt);
  if (!jwt) return false;

  // ── Check JWT expiry (keep 5 min safety margin) ──
  try {
    const decoded = decodeJwt(jwt);
    const nowInSec = Math.floor(Date.now() / 1000);
    if (decoded.exp && decoded.exp < nowInSec + 300) {
      return false;
    }
  } catch {
    return false;
  }

  const net = network ?? getStoredNetwork();
  const epoch = await getCurrentEpoch(net);
  const maxEpoch = epoch + 30;

  const ephemeralKeyPair = new Ed25519Keypair();
  const randomness = generateRandomness();
  const extendedKey = getExtendedEphemeralPublicKey(ephemeralKeyPair.getPublicKey());

  // ── Call prover with same JWT, new ephemeral key ──
  const resp = await fetch('/api/v1/zklogin/authenticate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      jwt,
      extendedEphemeralPublicKey: extendedKey,
      maxEpoch,
      jwtRandomness: randomness,
      keyClaimName: 'sub',
      network: net,
    }),
  });

  if (!resp.ok) {
    const errData = await resp.json().catch(() => ({}));
    console.warn('Silent zkLogin refresh failed:', errData);
    return false;
  }

  const data = await resp.json();

  // ── Update localStorage with fresh session data ──
  const proofData = normalizeProofData(data.proof_data || {});

  localStorage.setItem(ZK_KEYS.ephemeralSecretKey, ephemeralKeyPair.getSecretKey());
  localStorage.setItem(ZK_KEYS.randomness, randomness);
  localStorage.setItem(ZK_KEYS.maxEpoch, String(maxEpoch));
  localStorage.setItem(ZK_KEYS.proofData, JSON.stringify(proofData));
  localStorage.setItem(ZK_KEYS.salt, data.salt);

  const decodedJWT = decodeJwt(jwt);
  const newAddressSeed = genAddressSeed(
    data.salt, 'sub', decodedJWT.sub!, decodedJWT.aud!,
  ).toString();
  localStorage.setItem(ZK_KEYS.addressSeed, newAddressSeed);

  return true;
}

/**
 * Ensure the zkLogin session is valid, silently refreshing if needed.
 *
 * Call this before any transaction signing.  Returns false only when a
 * full OAuth re-login is required (JWT expired).
 */
export async function ensureValidSession(network?: SuiNetwork): Promise<boolean> {
  const jwt = localStorage.getItem(ZK_KEYS.jwt);
  if (!jwt) return false;

  if (await isSessionExpired(network)) {
    return await refreshZkLoginSession(network);
  }
  return true;
}

// ── OAuth flow ────────────────────────────────────────────────────────

export async function beginZkLogin(network: SuiNetwork): Promise<void> {
  clearZkLoginSession();

  const epoch = await getCurrentEpoch(network);
  const maxEpoch = epoch + 30;

  const ephemeralKeyPair = new Ed25519Keypair();
  const randomness = generateRandomness();
  const nonce = generateNonce(
    ephemeralKeyPair.getPublicKey(),
    maxEpoch,
    randomness,
  );

  localStorage.setItem(ZK_KEYS.ephemeralSecretKey, ephemeralKeyPair.getSecretKey());
  localStorage.setItem(ZK_KEYS.randomness, randomness);
  localStorage.setItem(ZK_KEYS.maxEpoch, String(maxEpoch));

  const params = new URLSearchParams({
    client_id: GOOGLE_CLIENT_ID,
    redirect_uri: REDIRECT_URI,
    response_type: 'id_token',
    scope: 'openid email',
    nonce,
  });
  window.location.href =
    `https://accounts.google.com/o/oauth2/v2/auth?${params}`;
}

export async function completeZkLogin(
  idToken: string,
): Promise<ZkLoginResult> {
  const ephemeralSecretKey = localStorage.getItem(ZK_KEYS.ephemeralSecretKey);
  const randomness = localStorage.getItem(ZK_KEYS.randomness);
  const maxEpoch = localStorage.getItem(ZK_KEYS.maxEpoch);

  if (!ephemeralSecretKey || !randomness || !maxEpoch) {
    throw new Error('Session expired. Please login again.');
  }

  const ephemeralKeyPair = Ed25519Keypair.fromSecretKey(ephemeralSecretKey);
  const extendedKey = getExtendedEphemeralPublicKey(
    ephemeralKeyPair.getPublicKey(),
  );

  const network = getStoredNetwork();

  const resp = await fetch('/api/v1/zklogin/authenticate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      jwt: idToken,
      extendedEphemeralPublicKey: extendedKey,
      maxEpoch: Number(maxEpoch),
      jwtRandomness: randomness,
      keyClaimName: 'sub',
      network,
    }),
  });

  if (!resp.ok) {
    const err = await resp.json().catch(() => ({}));
    throw new Error(err.detail || 'Authentication failed');
  }

  const data = await resp.json();

  const proofData = normalizeProofData(data.proof_data || {});

  localStorage.setItem(ZK_KEYS.jwt, idToken);
  localStorage.setItem(ZK_KEYS.proofData, JSON.stringify(proofData));
  localStorage.setItem(ZK_KEYS.salt, data.salt);

  const decodedJWT = decodeJwt(idToken);
  const addressSeed = genAddressSeed(data.salt, 'sub', decodedJWT.sub!, decodedJWT.aud!).toString();
  localStorage.setItem(ZK_KEYS.addressSeed, addressSeed);

  const suiAddress = jwtToAddress(idToken, data.salt, false);
  localStorage.setItem(ZK_KEYS.suiAddress, suiAddress);

  return {
    sessionToken: data.session_token,
    suiAddress,
    oauthEmail: data.email,
    oauthProvider: 'google',
  };
}
