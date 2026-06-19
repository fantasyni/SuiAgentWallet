import { useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuthStore } from '@/stores/auth';

export default function AuthCallbackPage() {
  const navigate = useNavigate();
  const handleAuthCallback = useAuthStore((s) => s.handleAuthCallback);
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
  const calledRef = useRef(false);

  useEffect(() => {
    if (calledRef.current) return;
    calledRef.current = true;

    const hash = window.location.hash.substring(1);
    const hashParams = new URLSearchParams(hash);
    const idToken = hashParams.get('id_token');

    if (idToken) {
      handleAuthCallback(idToken)
        .then(() => navigate('/home', { replace: true }))
        .catch((err: unknown) => {
          console.error('zkLogin failed:', err);
          navigate('/login?error=auth_failed', { replace: true });
        });
    } else {
      navigate('/login?error=no_token', { replace: true });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (isAuthenticated) {
    return null;
  }

  return (
    <div className="flex h-screen items-center justify-center bg-white dark:bg-gray-950">
      <div className="text-center">
        <div className="mx-auto h-8 w-8 animate-spin rounded-full border-2 border-blue-600 border-t-transparent" />
        <p className="mt-4 text-gray-500">Signing in...</p>
      </div>
    </div>
  );
}
